---
name: clean-clipboard
description: Reliably transfer long or indentation-sensitive copy-paste blocks (YAML, Nix, Python, JSON, systemd units) to the user's Wayland clipboard without TUI line-wrapping or tab conversion.
---

# Clean Clipboard Transfer (Wayland + TUI)

Use this workflow whenever the user must copy-paste a long or deeply-indented block (especially YAML, Python, Nix, JSON, or multi-line configs) from the `agy` terminal interface into a browser or external GUI.

## Why Direct Terminal Copy and Agent `wl-copy` Fail

1. **TUI Tab Conversion:** Glamour and kitty can wrap long lines or convert deep space indentation (16+ spaces) into literal `\t` tabs, which breaks YAML and other indentation-sensitive formats.
2. **Subshell Clipboard Clearing:** Running `wl-copy` directly inside an agent `run_command` subshell clears the Wayland clipboard as soon as the subshell exits.

## Procedure

1. Write the exact, clean, space-indented content to a temporary file under `/tmp/` using `write_file` (for example, `/tmp/arrived-home.yaml`).
2. Verify there are no unintended tabs (`\t`) in YAML or space-indented files.
3. Give the user the single copy command to run in their own Wayland terminal:

   `wl-copy < /tmp/<filename>`

4. Instruct the user to paste into the target editor (`Ctrl+A`, `Ctrl+V` when replacing existing template text).
