{ config, pkgs, ... }: {
  services.hypridle = {
    enable = true;
    settings = {
      general = {
        lock_cmd = "pidof swaylock || swaylock -f";
        before_sleep_cmd = "loginctl lock-session";
        after_sleep_cmd = "hyprctl eval 'hl.dispatch(hl.dsp.dpms({ action = \"on\" }))'; ~/.dotfiles/home/hyprland/scripts/refresh-graphics.sh";
      };

      listener = [
        {
          # Turn off screens after 5 minutes of inactivity
          timeout = 300;
          on-timeout = "hyprctl eval 'hl.dispatch(hl.dsp.dpms({ action = \"off\" }))'";
          on-resume = "hyprctl eval 'hl.dispatch(hl.dsp.dpms({ action = \"on\" }))'";
        }
        {
          # Lock session after 6 minutes of inactivity
          timeout = 360;
          on-timeout = "loginctl lock-session";
        }
        {
          # Suspend after 8 minutes only when on battery power
          timeout = 480;
          on-timeout = "systemd-ac-power || systemctl suspend";
        }
      ];
    };
  };
}
