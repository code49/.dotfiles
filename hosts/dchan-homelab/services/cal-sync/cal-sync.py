#!/usr/bin/env python3
"""Sync multiple source calendars into one unified Google Calendar.

Preserves event titles while stripping descriptions, locations, and attendees.
Expands recurring events so deleting a single occurrence (e.g. a holiday)
removes only that instance from the unified calendar.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import sys
from pathlib import Path
from typing import Any

from google.oauth2 import service_account
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/calendar"]
SYNC_TAG = "homelab-cal-sync"
DEFAULT_STATE_DIR = Path("/var/lib/cal-sync")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("cal-sync")


def compute_hash(summary: str, start: dict[str, Any], end: dict[str, Any]) -> str:
    payload = json.dumps(
        {"summary": summary, "start": start, "end": end},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def fetch_google_events(
    service: Any,
    source: dict[str, Any],
    time_min: str,
    time_max: str,
) -> dict[str, dict[str, Any]]:
    cal_id = source["id"]
    include_all_day = bool(source.get("include_all_day", False))
    prefix = source.get("title_prefix", "")
    events: dict[str, dict[str, Any]] = {}

    page_token: str | None = None
    while True:
        resp = (
            service.events()
            .list(
                calendarId=cal_id,
                timeMin=time_min,
                timeMax=time_max,
                singleEvents=True,
                orderBy="startTime",
                pageToken=page_token,
            )
            .execute()
        )
        for item in resp.get("items", []):
            if item.get("status") == "cancelled":
                continue
            # Skip events explicitly marked as "Free"
            if item.get("transparency") == "transparent":
                continue

            start = item.get("start", {})
            end = item.get("end", {})
            is_all_day = "date" in start and "dateTime" not in start
            if is_all_day and not include_all_day:
                continue

            summary = f"{prefix}{item.get('summary') or 'Busy'}".strip()
            norm_start = {"date": start["date"]} if is_all_day else {"dateTime": start["dateTime"]}
            norm_end = {"date": end["date"]} if is_all_day else {"dateTime": end["dateTime"]}
            source_key = f"{cal_id}::{item['id']}"

            events[source_key] = {
                "summary": summary,
                "start": norm_start,
                "end": norm_end,
                "hash": compute_hash(summary, norm_start, norm_end),
            }

        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    return events


def fetch_target_synced_events(
    service: Any,
    target_cal_id: str,
    time_min: str,
    time_max: str,
) -> dict[str, dict[str, Any]]:
    synced: dict[str, dict[str, Any]] = {}
    page_token: str | None = None

    while True:
        resp = (
            service.events()
            .list(
                calendarId=target_cal_id,
                timeMin=time_min,
                timeMax=time_max,
                singleEvents=True,
                privateExtendedProperty=f"syncedBy={SYNC_TAG}",
                pageToken=page_token,
            )
            .execute()
        )
        for item in resp.get("items", []):
            if item.get("status") == "cancelled":
                continue
            priv = item.get("extendedProperties", {}).get("private", {})
            source_key = priv.get("sourceKey")
            if not source_key:
                continue
            synced[source_key] = {
                "event_id": item["id"],
                "hash": priv.get("sourceHash", ""),
                "summary": item.get("summary", ""),
            }

        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    return synced


def build_event_body(source_key: str, ev: dict[str, Any]) -> dict[str, Any]:
    return {
        "summary": ev["summary"],
        "start": ev["start"],
        "end": ev["end"],
        "transparency": "opaque",
        "extendedProperties": {
            "private": {
                "syncedBy": SYNC_TAG,
                "sourceKey": source_key,
                "sourceHash": ev["hash"],
            }
        },
    }


def run_sync(state_dir: Path, dry_run: bool) -> int:
    config_path = state_dir / "config.json"
    creds_path = state_dir / "service-account.json"

    if not config_path.exists() or not creds_path.exists():
        log.warning(
            "Missing %s or %s — skipping sync until configured.",
            config_path,
            creds_path,
        )
        return 0

    config = json.loads(config_path.read_text(encoding="utf-8"))
    target_cal_id = config["target_calendar_id"]
    sources = config.get("sources", [])
    days_back = int(config.get("days_back", 7))
    days_ahead = int(config.get("days_ahead", 90))

    now = dt.datetime.now(dt.timezone.utc)
    time_min = (now - dt.timedelta(days=days_back)).isoformat()
    time_max = (now + dt.timedelta(days=days_ahead)).isoformat()

    creds = service_account.Credentials.from_service_account_file(
        str(creds_path), scopes=SCOPES
    )
    service = build("calendar", "v3", credentials=creds, cache_discovery=False)

    desired: dict[str, dict[str, Any]] = {}
    for src in sources:
        if not src.get("enabled", True):
            continue
        src_type = src.get("type", "google")
        if src_type == "google":
            src_events = fetch_google_events(service, src, time_min, time_max)
            log.info("Source %-25s -> %d events", src.get("name", src["id"]), len(src_events))
            desired.update(src_events)
        else:
            log.warning("Unsupported source type %r (skipping)", src_type)

    existing = fetch_target_synced_events(service, target_cal_id, time_min, time_max)
    log.info("Target unified calendar currently has %d synced events", len(existing))

    created = updated = deleted = 0

    for key, ev in desired.items():
        if key not in existing:
            created += 1
            if dry_run:
                log.info("[DRY-RUN] CREATE: %s (%s)", ev["summary"], ev["start"])
            else:
                service.events().insert(
                    calendarId=target_cal_id,
                    body=build_event_body(key, ev),
                ).execute()
        elif existing[key]["hash"] != ev["hash"]:
            updated += 1
            if dry_run:
                log.info("[DRY-RUN] UPDATE: %s (%s)", ev["summary"], ev["start"])
            else:
                service.events().update(
                    calendarId=target_cal_id,
                    eventId=existing[key]["event_id"],
                    body=build_event_body(key, ev),
                ).execute()

    for key, old in existing.items():
        if key not in desired:
            deleted += 1
            if dry_run:
                log.info("[DRY-RUN] DELETE: %s (%s)", old["summary"], key)
            else:
                service.events().delete(
                    calendarId=target_cal_id,
                    eventId=old["event_id"],
                ).execute()

    log.info(
        "Sync complete%s: created=%d updated=%d deleted=%d unchanged=%d",
        " (dry-run)" if dry_run else "",
        created,
        updated,
        deleted,
        len(desired) - created - updated,
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync multiple calendars into one Google Calendar.")
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=DEFAULT_STATE_DIR,
        help="Directory holding config.json and service-account.json",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print planned changes without writing")
    args = parser.parse_args()
    return run_sync(args.state_dir, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
