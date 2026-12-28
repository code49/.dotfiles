#!/usr/bin/env python3
"""Connect to the CMU Cisco AnyConnect VPN (vpn.cmu.edu) using Firefox SSO + openconnect."""

import argparse
import os
import signal
import subprocess
import sys
import urllib.error
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET

GATEWAY = "https://vpn.cmu.edu/"
USER_AGENT = "AnyConnect Linux_64 4.10.07061"
PID_FILE = "/run/cmu-vpn.pid"
DEFAULT_GROUP = "Student VPN"


def post_xml(xml_body: str) -> ET.Element:
    req = urllib.request.Request(
        GATEWAY,
        data=xml_body.encode("utf-8"),
        headers={
            "User-Agent": USER_AGENT,
            "X-Aggregate-Auth": "1",
            "X-Transcend-Version": "1",
            "Content-Type": "application/xml",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
    return ET.fromstring(raw)


def is_vpn_active() -> bool:
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, "r", encoding="utf-8") as f:
                pid = int(f.read().strip())
            comm_path = f"/proc/{pid}/comm"
            if os.path.exists(comm_path):
                with open(comm_path, "r", encoding="utf-8") as cf:
                    if "openconnect" in cf.read():
                        return True
        except (OSError, ValueError):
            pass

    # Fallback: check if any tun interface has an IPv4 address
    res = subprocess.run(
        ["ip", "-o", "-4", "addr", "show"],
        capture_output=True,
        text=True,
        check=False,
    )
    for line in res.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].startswith("tun"):
            return True
    return False


def tty_print(msg: str) -> None:
    try:
        with open("/dev/tty", "w", encoding="utf-8") as tty:
            tty.write(msg + "\n")
            tty.flush()
    except OSError:
        print(msg, file=sys.stderr, flush=True)


def tty_prompt(prompt: str) -> str:
    with open("/dev/tty", "w", encoding="utf-8") as tty_out:
        tty_out.write(prompt)
        tty_out.flush()
    with open("/dev/tty", "r", encoding="utf-8") as tty_in:
        line = tty_in.readline()
    if not line:
        raise KeyboardInterrupt
    return line.strip()


def init_auth(group: str) -> tuple[str, str]:
    init_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<config-auth client="vpn" type="init" aggregate-auth-version="2">
  <version who="vpn">4.10.07061</version>
  <device-id>linux-64</device-id>
  <group-select>{group}</group-select>
  <group-access>{GATEWAY}</group-access>
  <capabilities>
    <auth-method>single-sign-on-v2</auth-method>
  </capabilities>
</config-auth>"""
    root = post_xml(init_xml)
    opaque_el = root.find("opaque")
    sso_url_el = root.find(".//sso-v2-login")
    if opaque_el is None or sso_url_el is None or not sso_url_el.text:
        raise RuntimeError("Failed to parse SSO login URL from vpn.cmu.edu.")
    opaque_xml = ET.tostring(opaque_el, encoding="unicode")
    return opaque_xml, sso_url_el.text.strip()


def exchange_token(opaque_xml: str, sso_token: str) -> str:
    reply_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<config-auth client="vpn" type="auth-reply" aggregate-auth-version="2">
  <version who="vpn">4.10.07061</version>
  <device-id>linux-64</device-id>
  <session-token/>
  <session-id/>
  {opaque_xml}
  <auth>
    <sso-token>{sso_token}</sso-token>
  </auth>
</config-auth>"""
    root = post_xml(reply_xml)
    if root.attrib.get("type") != "complete":
        err_el = root.find(".//error")
        msg = err_el.text.strip() if err_el is not None and err_el.text else "Authentication failed."
        tty_print("[cmu-vpn] Raw server response:\n" + ET.tostring(root, encoding="unicode"))
        raise RuntimeError(f"vpn.cmu.edu rejected token: {msg}")
    token_el = root.find("session-token")
    if token_el is None or not token_el.text:
        raise RuntimeError("vpn.cmu.edu did not return a session-token.")
    return token_el.text.strip()


def connect(group: str, foreground: bool) -> int:
    if is_vpn_active():
        tty_print("[cmu-vpn] Already connected.")
        return 0

    tty_print(f"[cmu-vpn] Starting SSO login ({group})...")
    opaque_xml, sso_url = init_auth(group)

    tty_print(f"[cmu-vpn] Opening Firefox: {sso_url}")
    webbrowser.open(sso_url)
    tty_print("[cmu-vpn] Complete CMU SSO + Duo, then press F12 -> Storage -> Cookies -> acSamlv2Token.")

    raw_token = tty_prompt("[cmu-vpn] Paste acSamlv2Token: ")
    if raw_token.startswith("acSamlv2Token="):
        raw_token = raw_token.split("=", 1)[1].strip()
    if not raw_token:
        tty_print("[cmu-vpn] Empty token, aborting.")
        return 1

    session_cookie = exchange_token(opaque_xml, raw_token)
    tty_print("[cmu-vpn] Token accepted. Starting openconnect...")

    cmd = [
        "sudo",
        "openconnect",
        "--protocol=anyconnect",
        f"--useragent={USER_AGENT}",
        "--cookie-on-stdin",
    ]
    if not foreground:
        cmd.extend(["--background", f"--pid-file={PID_FILE}"])
    cmd.append(GATEWAY)

    proc = subprocess.run(
        cmd,
        input=session_cookie + "\n",
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        tty_print(f"[cmu-vpn] openconnect exited with code {proc.returncode}.")
        return proc.returncode

    if not foreground:
        tty_print("[cmu-vpn] Connected in background (run 'cmu-vpn --disconnect' to stop).")
    return 0


def disconnect() -> int:
    if not os.path.exists(PID_FILE):
        tty_print("[cmu-vpn] No PID file found; VPN is not running.")
        return 0
    with open(PID_FILE, "r", encoding="utf-8") as f:
        pid = f.read().strip()
    proc = subprocess.run(["sudo", "kill", f"-{signal.SIGINT.value}", pid], check=False)
    if proc.returncode == 0:
        tty_print(f"[cmu-vpn] Sent SIGINT to openconnect (PID {pid}).")
    return proc.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="CMU Cisco AnyConnect SSO VPN helper")
    parser.add_argument("--ensure", action="store_true", help="Connect only if VPN is not active (for SSH Match exec)")
    parser.add_argument("--status", action="store_true", help="Print VPN status and exit")
    parser.add_argument("--disconnect", action="store_true", help="Disconnect background openconnect session")
    parser.add_argument("--foreground", action="store_true", help="Run openconnect in foreground")
    parser.add_argument("--group", default=DEFAULT_GROUP, help=f"VPN group (default: {DEFAULT_GROUP})")
    args = parser.parse_args()

    if args.status:
        if is_vpn_active():
            print("CMU VPN: connected")
            return 0
        print("CMU VPN: disconnected")
        return 1

    if args.disconnect:
        return disconnect()

    if args.ensure and is_vpn_active():
        return 0

    try:
        return connect(args.group, args.foreground)
    except KeyboardInterrupt:
        tty_print("\n[cmu-vpn] Cancelled.")
        return 1
    except (RuntimeError, urllib.error.URLError) as exc:
        tty_print(f"[cmu-vpn] Error: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
