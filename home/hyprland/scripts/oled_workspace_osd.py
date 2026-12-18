#!/usr/bin/env python3
"""Show a mako notification listing workspaces on the XG32UQDMS OLED monitor."""

import json
import os
import socket
import subprocess
import time

OLED_MODEL = "XG32UQDMS"
SYNC_HINT = "string:x-canonical-private-synchronous:oled-workspaces"
TIMEOUT_MS = "1500"
TRIGGER_EVENTS = (
    "workspace>>",
    "focusedmon>>",
    "moveworkspace>>",
    "createworkspace>>",
    "destroyworkspace>>",
)


def hyprctl_json(subcmd: str):
    """Run a hyprctl JSON query and return parsed data."""
    res = subprocess.run(
        ["hyprctl", subcmd, "-j"],
        capture_output=True,
        text=True,
        timeout=2,
        check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    return json.loads(res.stdout)


def workspace_sort_key(ws: dict):
    """Sort numeric workspaces numerically, then named workspaces."""
    name = str(ws.get("name", ""))
    if name.isdigit():
        return (0, int(name), name)
    return (1, int(ws.get("id", 0)), name)


def get_oled_state():
    """Return (focused, active_id, formatted_bar) for the OLED monitor, or None."""
    monitors = hyprctl_json("monitors")
    oled = next(
        (
            m
            for m in monitors
            if OLED_MODEL in m.get("model", "") or OLED_MODEL in m.get("description", "")
        ),
        None,
    )
    if not oled or oled.get("disabled", False):
        return None

    oled_name = oled.get("name", "")
    active_ws = oled.get("activeWorkspace") or {}
    active_id = active_ws.get("id")
    focused = bool(oled.get("focused", False))

    workspaces = [
        w
        for w in hyprctl_json("workspaces")
        if w.get("monitor") == oled_name and int(w.get("id", -1)) > 0
    ]
    workspaces.sort(key=workspace_sort_key)
    if not workspaces:
        return None

    parts = [
        f"[{w['name']}]" if w.get("id") == active_id else str(w["name"])
        for w in workspaces
    ]
    return focused, active_id, " ".join(parts)


def notify_oled(bar_text: str):
    """Send or replace the synchronous mako notification."""
    subprocess.run(
        ["notify-send", "-h", SYNC_HINT, "-t", TIMEOUT_MS, "OLED Workspaces", bar_text],
        check=False,
    )


def socket2_path() -> str:
    """Return the path to Hyprland socket2."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "")
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    return os.path.join(runtime_dir, "hypr", sig, ".socket2.sock")


def main():
    """Listen to Hyprland socket2 and update the OLED workspace notification."""
    last_active_id = None
    last_bar = None
    last_sent_at = 0.0

    while True:
        path = socket2_path()
        if not os.path.exists(path):
            time.sleep(1)
            continue

        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.connect(path)
                buf = ""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk.decode("utf-8", errors="ignore")
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        if not line.startswith(TRIGGER_EVENTS):
                            continue
                        state = get_oled_state()
                        if state is None:
                            continue
                        focused, active_id, bar_text = state
                        now = time.monotonic()
                        changed = active_id != last_active_id or bar_text != last_bar
                        if (focused or changed) and (changed or now - last_sent_at > 0.25):
                            notify_oled(bar_text)
                            last_active_id = active_id
                            last_bar = bar_text
                            last_sent_at = now
        except OSError:
            time.sleep(1)


if __name__ == "__main__":
    main()
