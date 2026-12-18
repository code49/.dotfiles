#!/usr/bin/env bash

awww-daemon & 
sleep 1
# awww img ~/Wallpapers/jwst_1.png & 
awww img ~/.dotfiles/wallpapers/backgroundblend.png &

# networking applet
nm-applet --indicator &

# bluetooth 
blueman-applet &

systemctl --user restart waybar & 

mako &

python3 ~/.dotfiles/home/hyprland/scripts/monitor_profile_manager.py daemon &
python3 ~/.dotfiles/home/hyprland/scripts/oled_workspace_osd.py &

# Disable internal display on startup if lid is already closed and external monitors are active
(
  sleep 2
  if grep -q "closed" /proc/acpi/button/lid/*/state 2>/dev/null && [ "$(hyprctl monitors -j | grep -c '"name"')" -gt 1 ]; then
    hyprctl eval 'hl.monitor({ output = "eDP-1", disabled = true })'
  fi
) &
