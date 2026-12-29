#!/usr/bin/env python3
"""Open blueman-manager and pavucontrol side-by-side (width = 0.5) on the active workspace."""

import json
import subprocess
import time

APPS = [
    {
        "name": "bluetooth",
        "cmd": ["blueman-manager"],
        "match": lambda c: (
            "blueman" in c.get("class", "").lower()
            or "blueman" in c.get("initialClass", "").lower()
            or "bluetooth devices" in c.get("title", "").lower()
        ),
    },
    {
        "name": "sound",
        "cmd": ["pavucontrol"],
        "match": lambda c: (
            "pavucontrol" in c.get("class", "").lower()
            or "pavucontrol" in c.get("initialClass", "").lower()
            or "volume control" in c.get("title", "").lower()
        ),
    },
]


def is_lua_mode() -> bool:
    res = subprocess.run(
        ["hyprctl", "dispatch", "hl.dsp.no_op()"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return res.returncode == 0


def dispatch(lua_mode: bool, lua_expr: str, legacy_args: list[str]) -> None:
    cmd = ["hyprctl", "dispatch", lua_expr] if lua_mode else ["hyprctl", "dispatch"] + legacy_args
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def get_clients() -> list[dict]:
    res = subprocess.run(
        ["hyprctl", "clients", "-j"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        check=False,
    )
    try:
        return json.loads(res.stdout) if res.stdout else []
    except json.JSONDecodeError:
        return []


def get_active_workspace() -> tuple[str, str]:
    """Return (workspace_name, dispatch_target) for the active workspace."""
    res = subprocess.run(
        ["hyprctl", "activeworkspace", "-j"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        check=False,
    )
    data = json.loads(res.stdout)
    ws_id = data.get("id", 1)
    ws_name = str(data.get("name", ws_id))
    target = ws_name if ws_name.isdigit() else f"name:{ws_name}"
    return ws_name, target


def find_client(match_fn) -> dict | None:
    for client in get_clients():
        if match_fn(client):
            return client
    return None


def main() -> None:
    lua_mode = is_lua_mode()
    ws_name, ws_target = get_active_workspace()
    addresses: list[str] = []

    for app in APPS:
        client = find_client(app["match"])
        if client is None:
            subprocess.Popen(
                app["cmd"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                client = find_client(app["match"])
                if client is not None:
                    break
                time.sleep(0.1)
        elif str(client.get("workspace", {}).get("name", "")) != ws_name:
            addr = client["address"]
            dispatch(
                lua_mode,
                f'hl.dsp.window.move({{ workspace = "{ws_target}", window = "address:{addr}", silent = true }})',
                ["movetoworkspacesilent", f"{ws_target},address:{addr}"],
            )

        if client is not None:
            addresses.append(client["address"])

    for addr in addresses:
        dispatch(
            lua_mode,
            f'hl.dsp.focus({{ window = "address:{addr}" }})',
            ["focuswindow", f"address:{addr}"],
        )
        time.sleep(0.1)
        dispatch(
            lua_mode,
            'hl.dsp.layout("colresize 0.5")',
            ["layoutmsg", "colresize 0.5"],
        )
        time.sleep(0.1)


if __name__ == "__main__":
    main()
