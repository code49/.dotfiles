#!/usr/bin/env python3
"""
Configuration-aware Hyprland startup workspace & app launcher (`ff s`).

Leverages monitor_profile_manager.py hardware signatures so each monitor/dock
setup can route workspaces to specific physical displays (port-agnostic) and
optionally override app placement or column widths.

Storage (mirrors monitor_profile_manager.py):
  ~/.config/hypr/startup_profiles/<hostname>/<hash>.json
  ~/.dotfiles/hosts/<hostname>/startup_profiles/<hash>.json

Usage:
  startup_apps.py [run]                 Launch startup workspaces for active setup
  startup_apps.py save [--name NAME]    Snapshot current workspace->monitor layout
  startup_apps.py status                Show active setup hash, profile, and resolved plan
  startup_apps.py edit                  Open active setup profile in $EDITOR
  startup_apps.py list                  List saved startup profiles for this host
  startup_apps.py path                  Print path to active setup profile
"""

import argparse
import copy
import json
import os
import shutil
import socket
import subprocess
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from monitor_profile_manager import get_setup_signature

HOSTNAME = socket.gethostname()
CONFIG_DIR = os.path.expanduser(f"~/.config/hypr/startup_profiles/{HOSTNAME}")
DOTFILES_DIR = os.path.expanduser(f"~/.dotfiles/hosts/{HOSTNAME}/startup_profiles")
LOG_FILE = "/tmp/startup_apps.log"

DEFAULT_FOCUS_WORKSPACE = "1"
DEFAULT_WS_ORDER = {
    "10": ["instagram_direct", "whatsapp", "messages", "discord"],
    "9": ["calendar", "notion"],
    "name:M": ["bluetooth", "sound", "spotify"],
}

DEFAULT_APPS = {
    "instagram_direct": {
        "type": "firefox",
        "profile": "dchan-personal",
        "url": "https://www.instagram.com/direct/inbox",
        "workspace": "10",
        "resize": 0.5,
        "match": lambda c: c.get("class") == "firefox" and "instagram" in c.get("title", "").lower(),
    },
    "whatsapp": {
        "type": "firefox",
        "profile": "dchan-personal",
        "url": "https://web.whatsapp.com/",
        "workspace": "10",
        "resize": 0.5,
        "match": lambda c: c.get("class") == "firefox" and "whatsapp" in c.get("title", "").lower(),
    },
    "messages": {
        "type": "firefox",
        "profile": "dchan-personal",
        "url": "https://messages.google.com/web/conversations",
        "workspace": "10",
        "resize": 0.5,
        "match": lambda c: (
            c.get("class") == "firefox"
            and "messages" in c.get("title", "").lower()
            and "instagram" not in c.get("title", "").lower()
        ),
    },
    "discord": {
        "type": "detached",
        "cmd": ["discord"],
        "workspace": "10",
        "resize": 1.0,
        "match": lambda c: (
            (
                "discord" in c.get("class", "").lower()
                or "discord" in c.get("initialClass", "").lower()
                or "discord" in c.get("title", "").lower()
            )
            and "updater" not in c.get("title", "").lower()
            and "updater" not in c.get("initialTitle", "").lower()
        ),
    },
    "calendar": {
        "type": "firefox",
        "profile": "dchan-personal",
        "url": "https://calendar.google.com/calendar/u/0/r/customday",
        "workspace": "9",
        "resize": 0.4,
        "match": lambda c: c.get("class") == "firefox" and "calendar" in c.get("title", "").lower(),
    },
    "notion": {
        "type": "firefox",
        "profile": "dchan-personal",
        "url": "https://www.notion.so/davidlechan/d03cd6231ead496e808bdf0fe03f8566",
        "workspace": "9",
        "resize": 0.6,
        "match": lambda c: c.get("class") == "firefox" and "notion" in c.get("title", "").lower(),
    },
    "bluetooth": {
        "type": "detached",
        "cmd": ["blueman-manager"],
        "workspace": "name:M",
        "resize": 0.5,
        "match": lambda c: (
            "blueman" in c.get("class", "").lower()
            or "blueman" in c.get("initialClass", "").lower()
            or "bluetooth devices" in c.get("title", "").lower()
        ),
    },
    "sound": {
        "type": "detached",
        "cmd": ["pavucontrol"],
        "workspace": "name:M",
        "resize": 0.5,
        "match": lambda c: (
            "pavucontrol" in c.get("class", "").lower()
            or "pavucontrol" in c.get("initialClass", "").lower()
            or "volume control" in c.get("title", "").lower()
        ),
    },
    "spotify": {
        "type": "detached",
        "cmd": ["spotify"],
        "workspace": "name:M",
        "resize": 1.0,
        "match": lambda c: (
            "spotify" in c.get("class", "").lower()
            or "spotify" in c.get("initialClass", "").lower()
            or "spotify" in c.get("title", "").lower()
        ),
    },
}


def log(msg):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    log_line = f"[{timestamp}] {msg}\n"
    print(log_line, end="")
    try:
        with open(LOG_FILE, "a") as f:
            f.write(log_line)
    except Exception:
        pass


def notify(title, message):
    try:
        subprocess.run(["notify-send", "-a", "StartupApps", "-i", "firefox", title, message], check=False)
    except Exception:
        pass


def run_cmd(cmd):
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return result.stdout.strip()


IS_LUA = None


def is_lua_mode():
    global IS_LUA
    if IS_LUA is not None:
        return IS_LUA
    res = subprocess.run(["hyprctl", "dispatch", "hl.dsp.no_op()"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    IS_LUA = (res.returncode == 0)
    return IS_LUA


def dispatch_cmd(lua_expr, legacy_args):
    """Execute a hyprctl dispatch command supporting both Lua and legacy syntax."""
    if is_lua_mode():
        cmd = ["hyprctl", "dispatch", lua_expr]
    else:
        cmd = ["hyprctl", "dispatch"] + legacy_args
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        err_msg = res.stderr.strip() or res.stdout.strip()
        log(f"Dispatch error ({res.returncode}) running {cmd}: {err_msg}")
    return res.stdout.strip()


def launch_detached(cmd):
    """Launch process detached via double fork so bwrap --die-with-parent survives script exit."""
    pid = os.fork()
    if pid == 0:
        os.setsid()
        pid2 = os.fork()
        if pid2 == 0:
            devnull = os.open(os.devnull, os.O_RDWR)
            os.dup2(devnull, 0)
            os.dup2(devnull, 1)
            os.dup2(devnull, 2)
            os.close(devnull)
            os.execvp(cmd[0], cmd)
        else:
            os._exit(0)
    os.waitpid(pid, 0)


def get_clients():
    try:
        return json.loads(run_cmd(["hyprctl", "clients", "-j"]))
    except Exception as e:
        log(f"Error getting clients: {e}")
        return []


def get_active_workspace():
    try:
        data = json.loads(run_cmd(["hyprctl", "activeworkspace", "-j"]))
        ws_id = data.get("id", 1)
        ws_name = data.get("name", "")
        if ws_id < 0 and ws_name:
            return f"name:{ws_name}"
        return str(ws_id)
    except Exception:
        return "1"


def get_monitors():
    try:
        return json.loads(run_cmd(["hyprctl", "monitors", "-j"]))
    except Exception as e:
        log(f"Error getting monitors: {e}")
        return []


def get_workspaces():
    try:
        return json.loads(run_cmd(["hyprctl", "workspaces", "-j"]))
    except Exception as e:
        log(f"Error getting workspaces: {e}")
        return []


def ensure_dirs():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    if os.path.exists(os.path.expanduser(f"~/.dotfiles/hosts/{HOSTNAME}")):
        os.makedirs(DOTFILES_DIR, exist_ok=True)


def normalize_ws(ws):
    """Normalize workspace identifiers: ints -> '10', named -> 'name:M'."""
    s = str(ws).strip()
    if s.startswith("name:") or s.startswith("special:"):
        return s
    if s.isdigit():
        return s
    return f"name:{s}"


def monitor_hw_id(mon):
    """Return a stable hardware identifier for a monitor dict."""
    desc = (mon.get("description") or "").strip()
    if desc:
        return desc
    parts = [p.strip() for p in [mon.get("make", ""), mon.get("model", ""), mon.get("serial", "")] if p and p.strip()]
    if parts:
        return " ".join(parts)
    return (mon.get("name") or "").strip()


def detect_default_primary(monitors):
    """Fallback primary monitor heuristic: prefer external over eDP-1, prioritizing DP-2."""
    if not monitors:
        return "eDP-1"
    external = [m["name"] for m in monitors if not m.get("name", "").startswith("eDP")]
    if "DP-2" in external:
        return "DP-2"
    if external:
        return external[0]
    return monitors[0]["name"]


def resolve_monitor(ref, monitors, fallback_primary):
    """
    Resolve a monitor reference to an active Hyprland connector name.
    Supports logical aliases ('primary', 'internal', 'external'), exact hardware
    description/serial/model/port, or case-insensitive substring matching.
    """
    if not monitors:
        return fallback_primary
    if not ref or ref == "primary":
        return fallback_primary
    if ref == "internal":
        for m in monitors:
            if m.get("name", "").startswith("eDP"):
                return m["name"]
        return fallback_primary
    if ref == "external":
        for m in monitors:
            if not m.get("name", "").startswith("eDP"):
                return m["name"]
        return fallback_primary

    ref_str = str(ref).strip()
    ref_lower = ref_str.lower()

    # 1. Exact match on description, serial, model, or connector name
    for m in monitors:
        for field in ("description", "serial", "model", "name"):
            val = (m.get(field) or "").strip()
            if val and val == ref_str:
                return m["name"]

    # 2. Case-insensitive exact match
    for m in monitors:
        for field in ("description", "serial", "model", "name"):
            val = (m.get(field) or "").strip().lower()
            if val and val == ref_lower:
                return m["name"]

    # 3. Case-insensitive substring match against hardware identity
    for m in monitors:
        haystack = " ".join([
            m.get("name", ""),
            m.get("make", ""),
            m.get("model", ""),
            m.get("serial", ""),
            m.get("description", ""),
        ]).lower()
        if ref_lower in haystack:
            return m["name"]

    log(f"Warning: monitor reference '{ref_str}' not matched; falling back to '{fallback_primary}'.")
    return fallback_primary


def get_profile_paths(sig_hash):
    conf_path = os.path.join(CONFIG_DIR, f"{sig_hash}.json")
    dot_path = os.path.join(DOTFILES_DIR, f"{sig_hash}.json")
    return conf_path, dot_path


def load_profile(sig_hash):
    """
    Load startup profile for sig_hash.
    Checks ~/.config/hypr/startup_profiles/<host>/<hash>.json, then syncs from
    ~/.dotfiles/hosts/<host>/startup_profiles/<hash>.json, then checks default.json.
    Returns (profile_dict_or_None, source_path_or_None).
    """
    ensure_dirs()
    candidates = []
    if sig_hash:
        candidates.append((sig_hash, True))
    candidates.append(("default", False))

    for key, sync_from_dot in candidates:
        conf_path, dot_path = get_profile_paths(key)
        if not os.path.exists(conf_path) and os.path.exists(dot_path):
            if sync_from_dot:
                try:
                    shutil.copy2(dot_path, conf_path)
                except Exception:
                    pass
            else:
                conf_path = dot_path

        path_to_read = conf_path if os.path.exists(conf_path) else (dot_path if os.path.exists(dot_path) else None)
        if path_to_read:
            try:
                with open(path_to_read, "r") as f:
                    return json.load(f), path_to_read
            except Exception as e:
                log(f"Error reading startup profile {path_to_read}: {e}")

    return None, None


def save_profile_data(sig_hash, data):
    """Save profile JSON to CONFIG_DIR and sync to DOTFILES_DIR."""
    ensure_dirs()
    conf_path, dot_path = get_profile_paths(sig_hash)
    with open(conf_path, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")

    synced_dot = None
    if os.path.exists(DOTFILES_DIR):
        shutil.copy2(conf_path, dot_path)
        synced_dot = dot_path
    return conf_path, synced_dot


def build_dict_matcher(spec):
    """Build a client-matching callable from a JSON dict specification."""
    cls_eq = spec.get("class")
    cls_contains = spec.get("class_contains")
    title_contains = spec.get("title_contains")
    title_excludes = spec.get("title_excludes")

    def _match(c):
        c_cls = (c.get("class") or "").lower()
        c_icls = (c.get("initialClass") or "").lower()
        c_title = (c.get("title") or "").lower()
        c_ititle = (c.get("initialTitle") or "").lower()

        if cls_eq and c_cls != cls_eq.lower():
            return False
        if cls_contains and cls_contains.lower() not in c_cls and cls_contains.lower() not in c_icls:
            return False
        if title_contains and title_contains.lower() not in c_title and title_contains.lower() not in c_ititle:
            return False
        if title_excludes and (title_excludes.lower() in c_title or title_excludes.lower() in c_ititle):
            return False
        return True

    return _match


def build_execution_plan(profile, monitors):
    """
    Merge built-in defaults with an optional startup profile and resolve all
    monitor references against live connected monitors.
    """
    fallback_primary = detect_default_primary(monitors)
    profile = profile or {}

    primary_ref = profile.get("primary_monitor")
    primary_monitor = resolve_monitor(primary_ref, monitors, fallback_primary) if primary_ref else fallback_primary
    focus_ws = normalize_ws(profile.get("focus_workspace", DEFAULT_FOCUS_WORKSPACE))

    # Build app registry from defaults + overrides.apps
    apps = {}
    for app_id, cfg in DEFAULT_APPS.items():
        apps[app_id] = dict(cfg)
        apps[app_id]["id"] = app_id
        apps[app_id]["enabled"] = True

    app_overrides = (profile.get("overrides") or {}).get("apps") or {}
    for app_id, ov in app_overrides.items():
        if not isinstance(ov, dict):
            continue
        if app_id in apps:
            entry = apps[app_id]
        else:
            entry = {
                "id": app_id,
                "type": "detached" if "cmd" in ov else "firefox",
                "profile": ov.get("profile", "dchan-personal"),
                "url": ov.get("url", ""),
                "urls": list(ov.get("urls") or []),
                "cmd": ov.get("cmd", []),
                "workspace": normalize_ws(ov.get("workspace", "1")),
                "resize": ov.get("resize"),
                "merge": ov.get("merge"),
                "enabled": True,
                "match": build_dict_matcher(ov["match"]) if isinstance(ov.get("match"), dict) else (lambda c: False),
            }
            apps[app_id] = entry

        if "enabled" in ov:
            entry["enabled"] = bool(ov["enabled"])
        if "workspace" in ov and ov["workspace"] is not None:
            entry["workspace"] = normalize_ws(ov["workspace"])
        if "resize" in ov:
            entry["resize"] = ov["resize"]
        if "merge" in ov:
            entry["merge"] = ov["merge"]
        if "profile" in ov:
            entry["profile"] = ov["profile"]
        if "url" in ov:
            entry["url"] = ov["url"]
            entry["type"] = "firefox"
        if "urls" in ov and isinstance(ov["urls"], list):
            entry["urls"] = list(ov["urls"])
            entry["type"] = "firefox"
        if "cmd" in ov:
            entry["cmd"] = ov["cmd"]
            entry["type"] = "detached"
        if isinstance(ov.get("match"), dict):
            entry["match"] = build_dict_matcher(ov["match"])

    # Normalize workspace configs from profile
    raw_ws_cfg = profile.get("workspaces") or {}
    ws_cfg = {}
    for raw_k, val in raw_ws_cfg.items():
        norm_k = normalize_ws(raw_k)
        if isinstance(val, str):
            ws_cfg[norm_k] = {"monitor": val}
        elif isinstance(val, dict):
            ws_cfg[norm_k] = dict(val)

    # Assemble workspace -> ordered app_ids
    ws_targets = {}
    assigned = set()

    # 1. Explicit per-workspace app lists from profile
    for ws, cfg in ws_cfg.items():
        if cfg.get("enabled", True) is False:
            continue
        if "apps" in cfg and isinstance(cfg["apps"], list):
            ids = [aid for aid in cfg["apps"] if aid in apps and apps[aid].get("enabled", True)]
            if ids:
                ws_targets[ws] = ids
                assigned.update(ids)
                for aid in ids:
                    apps[aid]["workspace"] = ws

    # 2. Default workspace ordering for remaining enabled apps
    for ws, default_ids in DEFAULT_WS_ORDER.items():
        for aid in default_ids:
            if aid in assigned or not apps[aid].get("enabled", True):
                continue
            target_ws = apps[aid]["workspace"]
            if ws_cfg.get(target_ws, {}).get("enabled", True) is False:
                continue
            ws_targets.setdefault(target_ws, []).append(aid)
            assigned.add(aid)

    # 3. Any custom apps added via overrides.apps
    for aid, entry in apps.items():
        if aid in assigned or not entry.get("enabled", True):
            continue
        target_ws = entry["workspace"]
        if ws_cfg.get(target_ws, {}).get("enabled", True) is False:
            continue
        ws_targets.setdefault(target_ws, []).append(aid)
        assigned.add(aid)

    # Resolve target monitor for every workspace
    all_ws = set(ws_targets.keys()) | set(ws_cfg.keys()) | {focus_ws}
    ws_monitors = {}
    ws_show = []
    for ws in all_ws:
        cfg = ws_cfg.get(ws, {})
        mon_ref = cfg.get("monitor")
        ws_monitors[ws] = resolve_monitor(mon_ref, monitors, primary_monitor) if mon_ref else primary_monitor
        if cfg.get("show") is True and ws != focus_ws:
            ws_show.append(ws)

    return {
        "primary_monitor": primary_monitor,
        "focus_workspace": focus_ws,
        "apps": apps,
        "ws_targets": ws_targets,
        "ws_monitors": ws_monitors,
        "ws_show": ws_show,
    }


def _get_window_scroll_ratio(addr, monitors_by_id):
    """Return the window's current size fraction along its monitor's scroll axis, or None."""
    clients = get_clients()
    c = next((client for client in clients if client.get("address") == addr), None)
    if not c:
        return None
    m = monitors_by_id.get(c.get("monitor"))
    if not m:
        return None
    scale = m.get("scale") or 1.0
    reserved = m.get("reserved") or [0, 0, 0, 0]
    vertical = (m.get("transform", 0) % 2) == 1
    if vertical:
        usable = (m.get("width", 0) / scale) - reserved[1] - reserved[3]
        win_dim = (c.get("size") or [0, 0])[1]
    else:
        usable = (m.get("width", 0) / scale) - reserved[0] - reserved[2]
        win_dim = (c.get("size") or [0, 0])[0]
    if usable <= 0:
        return None
    return win_dim / usable


def resize_multiple_windows(resize_targets):
    if not resize_targets:
        return
    orig_ws = get_active_workspace()
    log(f"Performing resizes for: {resize_targets}. Current active workspace: {orig_ws}")

    monitors_by_id = {m.get("id"): m for m in get_monitors()}

    # Group by workspace to minimize switching
    by_ws = {}
    for addr, ws, width_val in resize_targets:
        by_ws.setdefault(ws, []).append((addr, width_val))

    for ws, items in by_ws.items():
        log(f"Switching to workspace {ws} for resizing...")
        dispatch_cmd(f'hl.dsp.focus({{ workspace = "{ws}" }})', ["workspace", str(ws)])
        time.sleep(0.15)
        for addr, width_val in items:
            target_ratio = None
            try:
                target_ratio = float(width_val)
            except (TypeError, ValueError):
                pass

            for attempt in range(1, 4):
                log(f"Focusing window {addr} and resizing column to {width_val} (attempt {attempt})...")
                dispatch_cmd(f'hl.dsp.focus({{ window = "address:{addr}" }})', ["focuswindow", f"address:{addr}"])
                time.sleep(0.15)
                dispatch_cmd(f'hl.dsp.layout("colresize {width_val}")', ["layoutmsg", f"colresize {width_val}"])
                time.sleep(0.15)

                if target_ratio is None:
                    break
                actual = _get_window_scroll_ratio(addr, monitors_by_id)
                if actual is not None and abs(actual - target_ratio) <= 0.06:
                    break
                log(f"Resize verify for {addr}: got ratio {actual}, expected ~{target_ratio}. Retrying...")
                time.sleep(0.2)

    log(f"Switching back to original workspace {orig_ws}...")
    dispatch_cmd(f'hl.dsp.focus({{ workspace = "{orig_ws}" }})', ["workspace", str(orig_ws)])


def check_internet(timeout=30.0, retry_interval=1.0):
    start_time = time.time()
    notified = False
    while time.time() - start_time < timeout:
        for host in ["1.1.1.1", "8.8.8.8"]:
            try:
                socket.create_connection((host, 53), timeout=1.0)
                if notified:
                    log("Internet connection established.")
                return True
            except OSError:
                pass
        if not notified and (time.time() - start_time) >= 2.0:
            log("Waiting for network connection...")
            notified = True
        time.sleep(retry_interval)
    return False


def launch_app(app):
    if app["type"] == "firefox":
        profile = app.get("profile", "dchan-personal")
        urls = app.get("urls") or ([app["url"]] if app.get("url") else [])
        cmd = ["firefox", "-p", profile, "-new-window"]
        if urls:
            cmd.append(urls[0])
        subprocess.Popen(cmd)
    elif app["type"] == "detached":
        cmd = app.get("cmd")
        if cmd:
            launch_detached(cmd)


def merge_windows(merge_targets):
    """Merge windows into an adjacent scrolling column/row via directional move."""
    if not merge_targets:
        return
    orig_ws = get_active_workspace()
    legacy_dir_map = {"left": "l", "right": "r", "up": "u", "down": "d"}
    for addr, ws, direction in merge_targets:
        dir_str = str(direction).lower()
        legacy_dir = legacy_dir_map.get(dir_str, dir_str)
        log(f"Merging window {addr} on workspace {ws} in direction '{dir_str}'...")
        dispatch_cmd(f'hl.dsp.focus({{ workspace = "{ws}" }})', ["workspace", str(ws)])
        time.sleep(0.15)
        dispatch_cmd(f'hl.dsp.focus({{ window = "address:{addr}" }})', ["focuswindow", f"address:{addr}"])
        time.sleep(0.15)
        dispatch_cmd(f'hl.dsp.window.move({{ direction = "{dir_str}" }})', ["movewindow", legacy_dir])
        time.sleep(0.2)
    dispatch_cmd(f'hl.dsp.focus({{ workspace = "{orig_ws}" }})', ["workspace", str(orig_ws)])


def open_extra_tabs(extra_tab_targets):
    """Open additional tabs inside already-placed Firefox windows."""
    if not extra_tab_targets:
        return
    orig_ws = get_active_workspace()
    for addr, ws, profile, extra_urls in extra_tab_targets:
        log(f"Opening {len(extra_urls)} extra tab(s) in window {addr} on workspace {ws}...")
        dispatch_cmd(f'hl.dsp.focus({{ workspace = "{ws}" }})', ["workspace", str(ws)])
        time.sleep(0.15)
        dispatch_cmd(f'hl.dsp.focus({{ window = "address:{addr}" }})', ["focuswindow", f"address:{addr}"])
        time.sleep(0.2)
        for u in extra_urls:
            log(f"Opening tab '{u}' in profile '{profile}'...")
            subprocess.Popen(["firefox", "-p", profile, "-new-tab", u])
            time.sleep(0.4)
    dispatch_cmd(f'hl.dsp.focus({{ workspace = "{orig_ws}" }})', ["workspace", str(orig_ws)])


def cmd_save(name=None):
    """Snapshot current workspace -> monitor assignments for the active display setup."""
    hostname, sig_hash, mon_info = get_setup_signature()
    if not sig_hash:
        print("Error: could not query Hyprland monitors.", file=sys.stderr)
        return 1

    monitors = get_monitors()
    workspaces = get_workspaces()

    # Map connector name -> stable hardware ID
    port_to_hw = {}
    for m in monitors:
        port_to_hw[m["name"]] = monitor_hw_id(m)

    # Determine focused monitor as primary
    focused_mon = next((m for m in monitors if m.get("focused")), None)
    primary_port = focused_mon["name"] if focused_mon else detect_default_primary(monitors)
    primary_hw = port_to_hw.get(primary_port, primary_port)

    # Preserve existing profile metadata/overrides if updating
    existing, _ = load_profile(sig_hash)
    if existing and existing.get("hash") != sig_hash:
        existing = None  # ignore default.json when saving a setup-specific profile

    existing_ws = (existing or {}).get("workspaces") or {}
    new_workspaces = {}

    # Keep existing per-workspace extra keys (e.g. apps/show/enabled) if present
    for raw_k, val in existing_ws.items():
        norm_k = normalize_ws(raw_k)
        new_workspaces[norm_k] = dict(val) if isinstance(val, dict) else {"monitor": val}

    # Record every currently active workspace in Hyprland
    for w in sorted(workspaces, key=lambda x: x.get("id", 0)):
        ws_id = w.get("id", 0)
        ws_name = w.get("name", "")
        ws_mon = w.get("monitor", "")
        if not ws_mon:
            continue
        if ws_name.startswith("special:"):
            continue
        ws_key = f"name:{ws_name}" if ws_id < 0 else str(ws_id)
        entry = new_workspaces.get(ws_key, {})
        entry["monitor"] = port_to_hw.get(ws_mon, ws_mon)
        new_workspaces[ws_key] = entry

    # Ensure standard startup workspaces exist in the saved profile
    for std_ws in [DEFAULT_FOCUS_WORKSPACE] + list(DEFAULT_WS_ORDER.keys()):
        if std_ws not in new_workspaces:
            new_workspaces[std_ws] = {"monitor": primary_hw}

    profile_data = {
        "hostname": hostname,
        "hash": sig_hash,
        "name": name if name is not None else (existing or {}).get("name", ""),
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "primary_monitor": primary_hw,
        "focus_workspace": (existing or {}).get("focus_workspace", DEFAULT_FOCUS_WORKSPACE),
        "monitors": mon_info,
        "workspaces": new_workspaces,
        "overrides": (existing or {}).get("overrides", {"apps": {}}),
    }

    conf_path, dot_path = save_profile_data(sig_hash, profile_data)

    print(f"Saved startup profile for setup [{sig_hash}] ({hostname})")
    print(f"  Config:   {conf_path}")
    if dot_path:
        print(f"  Dotfiles: {dot_path}")
    print(f"  Primary:  {primary_hw} ({primary_port})")
    print("  Workspaces:")
    for ws, cfg in new_workspaces.items():
        mon_ref = cfg.get("monitor", primary_hw) if isinstance(cfg, dict) else cfg
        resolved = resolve_monitor(mon_ref, monitors, primary_port)
        print(f"    {ws:<8} -> {resolved:<10} ({mon_ref})")

    notify("Startup Profile Saved", f"Saved workspace layout for setup [{sig_hash}] ({len(mon_info)} displays)")
    return 0


def cmd_status():
    """Print active display setup signature, loaded profile, and resolved launch plan."""
    hostname, sig_hash, mon_info = get_setup_signature()
    monitors = get_monitors()
    profile, profile_path = load_profile(sig_hash)
    plan = build_execution_plan(profile, monitors)

    print(f"Host:    {hostname}")
    print(f"Hash:    {sig_hash or 'unknown'}")
    if profile_path:
        label = f" ({profile.get('name')})" if profile and profile.get("name") else ""
        print(f"Profile: {profile_path}{label}")
    else:
        print("Profile: <built-in default> (run 'ff s save' to create one for this setup)")

    print(f"\nConnected Monitors ({len(monitors)}):")
    for m in monitors:
        hw = monitor_hw_id(m)
        primary_tag = " [primary]" if m["name"] == plan["primary_monitor"] else ""
        print(f"  {m['name']:<10} {hw} ({m.get('width')}x{m.get('height')}){primary_tag}")

    print(f"\nResolved Workspace Plan (focus: {plan['focus_workspace']} -> {plan['ws_monitors'][plan['focus_workspace']]}):")
    for ws, app_ids in plan["ws_targets"].items():
        mon = plan["ws_monitors"].get(ws, plan["primary_monitor"])
        app_desc = []
        for aid in app_ids:
            resize = plan["apps"][aid].get("resize")
            app_desc.append(f"{aid}({resize})" if resize is not None else aid)
        print(f"  {ws:<8} -> {mon:<10} : {', '.join(app_desc)}")

    return 0


def cmd_list():
    """List all saved startup profiles for this host."""
    ensure_dirs()
    seen = {}
    for directory in (DOTFILES_DIR, CONFIG_DIR):
        if not os.path.isdir(directory):
            continue
        for fname in sorted(os.listdir(directory)):
            if not fname.endswith(".json"):
                continue
            full = os.path.join(directory, fname)
            try:
                with open(full, "r") as f:
                    data = json.load(f)
                key = fname[:-5]
                seen[key] = (full, data)
            except Exception:
                pass

    _, active_hash, _ = get_setup_signature()
    if not seen:
        print(f"No startup profiles saved for {HOSTNAME}.")
        return 0

    print(f"Startup profiles for {HOSTNAME}:")
    for key, (path, data) in sorted(seen.items()):
        marker = "*" if key == active_hash else " "
        name = data.get("name") or ""
        n_mons = len(data.get("monitors") or [])
        updated = data.get("updated_at", "")
        label = f" [{name}]" if name else ""
        print(f" {marker} {key:<14}{label} ({n_mons} displays, updated {updated})")
    return 0


def cmd_edit():
    """Open active setup profile in $EDITOR, creating one first if missing."""
    _, sig_hash, _ = get_setup_signature()
    if not sig_hash:
        print("Error: could not determine active monitor setup hash.", file=sys.stderr)
        return 1

    conf_path, dot_path = get_profile_paths(sig_hash)
    if not os.path.exists(conf_path) and not os.path.exists(dot_path):
        print(f"No profile exists for setup [{sig_hash}]. Creating snapshot first...")
        rc = cmd_save()
        if rc != 0:
            return rc

    target = dot_path if os.path.exists(dot_path) else conf_path
    editor = os.environ.get("EDITOR") or os.environ.get("VISUAL") or "vi"
    rc = subprocess.run([editor, target]).returncode

    # Keep CONFIG_DIR and DOTFILES_DIR in sync after editing
    if rc == 0 and os.path.exists(target):
        if target == dot_path:
            ensure_dirs()
            shutil.copy2(dot_path, conf_path)
        elif os.path.exists(DOTFILES_DIR):
            shutil.copy2(conf_path, dot_path)
    return rc


def cmd_path():
    """Print path to the active setup's startup profile."""
    _, sig_hash, _ = get_setup_signature()
    if not sig_hash:
        return 1
    conf_path, dot_path = get_profile_paths(sig_hash)
    print(dot_path if os.path.exists(dot_path) else conf_path)
    return 0


def cmd_run():
    if os.path.exists(LOG_FILE):
        try:
            os.remove(LOG_FILE)
        except Exception:
            pass

    log("Starting startup_apps.py script...")

    # Check internet connectivity before opening external sites
    if not check_internet(timeout=30.0):
        log("Auto-start failed: No internet connection after timeout.")
        notify("Firefox Shortcuts", "Auto-start failed: No internet connection.")
        return 1

    hostname, sig_hash, _ = get_setup_signature()
    monitors = get_monitors()
    profile, profile_path = load_profile(sig_hash)
    plan = build_execution_plan(profile, monitors)

    primary_monitor = plan["primary_monitor"]
    focus_ws = plan["focus_workspace"]
    focus_mon = plan["ws_monitors"].get(focus_ws, primary_monitor)
    apps = plan["apps"]
    ws_targets = plan["ws_targets"]
    ws_monitors = plan["ws_monitors"]

    log(f"Host: {hostname} | Setup hash: {sig_hash} | Profile: {profile_path or 'built-in default'}")
    log(f"Primary monitor: {primary_monitor} | Focus workspace: {focus_ws} on {focus_mon}")
    for ws, t_ids in ws_targets.items():
        log(f"  Plan ws {ws} -> monitor {ws_monitors[ws]} : {t_ids}")

    # Focus the initial monitor and workspace before launching apps
    log(f"Focusing monitor {focus_mon} and workspace {focus_ws}...")
    dispatch_cmd(f'hl.dsp.focus({{ monitor = "{focus_mon}" }})', ["focusmonitor", focus_mon])
    dispatch_cmd(f'hl.dsp.focus({{ workspace = "{focus_ws}" }})', ["workspace", str(focus_ws)])
    dispatch_cmd(f'hl.dsp.workspace.move({{ workspace = "{focus_ws}", monitor = "{focus_mon}" }})', ["moveworkspacetomonitor", f"{focus_ws} {focus_mon}"])

    # 1. Start Firefox main process with landing page if any Firefox apps are scheduled
    has_firefox = any(
        apps[tid]["type"] == "firefox"
        for t_ids in ws_targets.values()
        for tid in t_ids
    )
    if has_firefox:
        log(f"Launching landing page on Workspace {focus_ws}...")
        subprocess.Popen(["firefox", "-p", "dchan-personal", "-new-window", "https://davidlechan.dev"])
        time.sleep(3.0)

    # 2. Launch all configured apps in workspace order
    for ws, t_ids in ws_targets.items():
        log(f"Launching Workspace {ws} apps (target monitor: {ws_monitors[ws]})...")
        for tid in t_ids:
            log(f"Launching {tid}...")
            launch_app(apps[tid])
            time.sleep(0.2)

    target_addresses = {}
    moved_targets = set()
    resized_workspaces = set()

    # Poll for up to 120 seconds (240 iterations * 0.5s)
    log("Starting polling loop for window placement...")
    for step in range(240):
        clients = get_clients()

        # 1. Detect and move target windows in strict left-to-right order per workspace
        for ws, t_ids in ws_targets.items():
            target_mon = ws_monitors.get(ws, primary_monitor)
            for tid in t_ids:
                if tid in moved_targets:
                    continue

                target_obj = apps[tid]
                c = next(
                    (
                        client for client in clients
                        if target_obj["match"](client)
                        and client.get("address") not in target_addresses.values()
                    ),
                    None,
                )

                if c:
                    addr = c["address"]
                    target_addresses[tid] = addr
                    expected_ws_name = str(ws).removeprefix("name:")
                    current_ws_id = c.get("workspace", {}).get("id")
                    current_ws_name = c.get("workspace", {}).get("name")
                    if current_ws_name != expected_ws_name:
                        log(f"Found target '{tid}' ({addr}) on workspace {current_ws_name or current_ws_id}. Moving silent to workspace {ws} (monitor {target_mon})...")
                        dispatch_cmd(
                            f'hl.dsp.window.move({{ workspace = "{ws}", follow = false, window = "address:{addr}" }})',
                            ["movetoworkspacesilent", f"{ws},address:{addr}"],
                        )
                        time.sleep(0.1)
                    else:
                        log(f"Target '{tid}' ({addr}) already on workspace {ws}.")
                    # Ensure workspace is located on its configured monitor now that it exists
                    dispatch_cmd(
                        f'hl.dsp.workspace.move({{ workspace = "{ws}", monitor = "{target_mon}" }})',
                        ["moveworkspacetomonitor", f"{ws} {target_mon}"],
                    )
                    moved_targets.add(tid)
                else:
                    # Target not ready yet. Pause processing subsequent targets for this workspace
                    # to maintain strict left-to-right window ordering, unless timed out.
                    if step < 60:  # 30 seconds grace period
                        break

        # 2. Check per workspace if all targets for that workspace are moved and pending resize
        for ws, t_ids in ws_targets.items():
            if ws not in resized_workspaces:
                if all(tid in moved_targets for tid in t_ids):
                    target_mon = ws_monitors.get(ws, primary_monitor)
                    log(f"All targets for Workspace {ws} moved. Enforcing monitor ({target_mon}), column order, and resizes...")

                    # Re-dispatch in strict left-to-right sequence to guarantee column ordering
                    for tid in t_ids:
                        c_addr = target_addresses.get(tid)
                        if c_addr:
                            dispatch_cmd(
                                f'hl.dsp.window.move({{ workspace = "{ws}", follow = false, window = "address:{c_addr}" }})',
                                ["movetoworkspacesilent", f"{ws},address:{c_addr}"],
                            )
                            time.sleep(0.1)

                    dispatch_cmd(
                        f'hl.dsp.workspace.move({{ workspace = "{ws}", monitor = "{target_mon}" }})',
                        ["moveworkspacetomonitor", f"{ws} {target_mon}"],
                    )

                    pending_merges = []
                    pending_resizes = []
                    extra_tabs = []
                    for tid in t_ids:
                        c_addr = target_addresses.get(tid)
                        if not c_addr:
                            continue
                        merge_dir = apps[tid].get("merge")
                        if merge_dir:
                            pending_merges.append((c_addr, ws, merge_dir))
                        resize_val = apps[tid].get("resize")
                        if resize_val is not None:
                            pending_resizes.append((c_addr, ws, resize_val))
                        app_urls = apps[tid].get("urls") or []
                        if apps[tid].get("type") == "firefox" and len(app_urls) > 1:
                            extra_tabs.append((c_addr, ws, apps[tid].get("profile", "dchan-personal"), app_urls[1:]))

                    if pending_merges:
                        time.sleep(0.2)
                        merge_windows(pending_merges)

                    if pending_resizes:
                        time.sleep(0.2)
                        resize_multiple_windows(pending_resizes)

                    if extra_tabs:
                        open_extra_tabs(extra_tabs)

                    resized_workspaces.add(ws)
                    log(f"Workspace {ws} windows successfully ordered and resized on {target_mon}.")

        # Exit loop early if all targets across all workspaces have been moved and resized
        all_target_ids = {tid for t_ids in ws_targets.values() for tid in t_ids}
        if moved_targets >= all_target_ids and len(resized_workspaces) == len(ws_targets):
            log("All workspace targets successfully placed and resized! Exiting loop early.")
            break

        time.sleep(0.5)
    else:
        log("Polling loop timed out. Performing fallback order & resize for any moved targets...")
        for ws, t_ids in ws_targets.items():
            if ws not in resized_workspaces:
                target_mon = ws_monitors.get(ws, primary_monitor)
                pending_merges = []
                pending_resizes = []
                extra_tabs = []
                for tid in t_ids:
                    if tid in moved_targets:
                        c_addr = target_addresses.get(tid)
                        if c_addr:
                            dispatch_cmd(
                                f'hl.dsp.window.move({{ workspace = "{ws}", follow = false, window = "address:{c_addr}" }})',
                                ["movetoworkspacesilent", f"{ws},address:{c_addr}"],
                            )
                            time.sleep(0.1)
                            merge_dir = apps[tid].get("merge")
                            if merge_dir:
                                pending_merges.append((c_addr, ws, merge_dir))
                            resize_val = apps[tid].get("resize")
                            if resize_val is not None:
                                pending_resizes.append((c_addr, ws, resize_val))
                            app_urls = apps[tid].get("urls") or []
                            if apps[tid].get("type") == "firefox" and len(app_urls) > 1:
                                extra_tabs.append((c_addr, ws, apps[tid].get("profile", "dchan-personal"), app_urls[1:]))
                dispatch_cmd(
                    f'hl.dsp.workspace.move({{ workspace = "{ws}", monitor = "{target_mon}" }})',
                    ["moveworkspacetomonitor", f"{ws} {target_mon}"],
                )
                if pending_merges:
                    merge_windows(pending_merges)
                if pending_resizes:
                    resize_multiple_windows(pending_resizes)
                if extra_tabs:
                    open_extra_tabs(extra_tabs)

    # Display any workspaces flagged with "show": true on their assigned monitors
    for ws in plan["ws_show"]:
        target_mon = ws_monitors.get(ws, primary_monitor)
        dispatch_cmd(f'hl.dsp.workspace.move({{ workspace = "{ws}", monitor = "{target_mon}" }})', ["moveworkspacetomonitor", f"{ws} {target_mon}"])
        dispatch_cmd(f'hl.dsp.focus({{ workspace = "{ws}" }})', ["workspace", str(ws)])
        time.sleep(0.1)

    # Return focus to the configured focus workspace on its monitor
    dispatch_cmd(f'hl.dsp.focus({{ monitor = "{focus_mon}" }})', ["focusmonitor", focus_mon])
    dispatch_cmd(f'hl.dsp.focus({{ workspace = "{focus_ws}" }})', ["workspace", str(focus_ws)])

    # Close the landing page splash screen at the end
    if has_firefox:
        log("Attempting to close the landing page window...")
        for _ in range(10):  # Try for up to 5 seconds
            clients = get_clients()
            landing_window = next(
                (
                    c for c in clients
                    if c.get("class") == "firefox"
                    and "david le chan" in c.get("title", "").lower()
                    and "dashboard" not in c.get("title", "").lower()
                    and c.get("address") not in target_addresses.values()
                ),
                None,
            )
            if landing_window:
                addr = landing_window["address"]
                log(f"Closing startup landing page window ({addr})...")
                dispatch_cmd(f'hl.dsp.window.close({{ window = "address:{addr}" }})', ["closewindow", f"address:{addr}"])
                break
            time.sleep(0.5)
        else:
            log("Landing page window not found or title did not load.")

    return 0


def main():
    parser = argparse.ArgumentParser(
        prog="ff s",
        description="Configuration-aware Hyprland startup workspace launcher.",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("run", help="Launch startup workspaces for the active monitor setup (default)")
    p_save = sub.add_parser("save", help="Snapshot current workspace->monitor layout for the active setup")
    p_save.add_argument("--name", "-n", default=None, help="Optional human-readable label for this setup")
    sub.add_parser("status", aliases=["show", "hash"], help="Show active setup hash, profile, and resolved workspace plan")
    sub.add_parser("edit", help="Open active setup profile in $EDITOR")
    sub.add_parser("list", help="List saved startup profiles for this host")
    sub.add_parser("path", help="Print path to active setup profile")

    args = parser.parse_args()
    cmd = args.command or "run"

    if cmd == "run":
        sys.exit(cmd_run())
    elif cmd == "save":
        sys.exit(cmd_save(name=args.name))
    elif cmd in ("status", "show", "hash"):
        sys.exit(cmd_status())
    elif cmd == "edit":
        sys.exit(cmd_edit())
    elif cmd == "list":
        sys.exit(cmd_list())
    elif cmd == "path":
        sys.exit(cmd_path())


if __name__ == "__main__":
    main()
