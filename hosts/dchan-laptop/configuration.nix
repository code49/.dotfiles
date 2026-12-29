{
  inputs,
  config,
  pkgs,
  systemSettings,
  userSettings,
  ...
}:

let
  # Keep the Logitech BRIO and monitor USB hub awake on AC power, and allow autosuspend on battery
  brioUsbPowerScript = pkgs.writeShellScript "brio-usb-power" ''
    mode="auto"
    if read -r online < /sys/class/power_supply/ACAD/online 2>/dev/null && [ "$online" = "1" ]; then
      mode="on"
    fi

    for dev in /sys/bus/usb/devices/*; do
      [ -r "$dev/idVendor" ] && [ -r "$dev/idProduct" ] && [ -w "$dev/power/control" ] || continue
      read -r vid < "$dev/idVendor"
      read -r pid < "$dev/idProduct"
      case "$vid:$pid" in
        046d:085e|0bda:0411|0bda:5411)
          printf '%s\n' "$mode" > "$dev/power/control"
          ;;
      esac
    done
  '';

  # Reset the monitor's USB 3.2 hub hosting the Logitech BRIO after DPMS wake or suspend
  resetBrioHub = pkgs.writeShellScriptBin "reset-brio-hub" ''
    set -eu
    sleep 3

    for dev in /sys/bus/usb/devices/*; do
      [ -r "$dev/idVendor" ] && [ -r "$dev/idProduct" ] || continue
      read -r vid < "$dev/idVendor"
      read -r pid < "$dev/idProduct"
      if [ "$vid:$pid" = "046d:085e" ]; then
        parent="''${dev%.*}"
        if [ -w "$parent/authorized" ]; then
          if [ -r "$parent/busnum" ] && [ -r "$parent/devnum" ]; then
            read -r busnum < "$parent/busnum"
            read -r devnum < "$parent/devnum"
            ${pkgs.usbutils}/bin/usbreset "$(printf '/dev/bus/usb/%03d/%03d' "$busnum" "$devnum")" 2>/dev/null || true
          fi
          printf '0\n' > "$parent/authorized"
          sleep 1
          printf '1\n' > "$parent/authorized"
        fi
        break
      fi
    done
  '';

  # Reset the Plugable UD-6950PDZ DisplayLink USB controller and restart dlm.service
  resetDisplayLink = pkgs.writeShellScriptBin "reset-displaylink" ''
    set -eu
    ${pkgs.systemd}/bin/systemctl stop dlm.service || true

    for dev in /sys/bus/usb/devices/*; do
      [ -r "$dev/idVendor" ] && [ -r "$dev/idProduct" ] || continue
      read -r vid < "$dev/idVendor"
      read -r pid < "$dev/idProduct"
      if [ "$vid:$pid" = "17e9:6011" ]; then
        if [ -r "$dev/busnum" ] && [ -r "$dev/devnum" ]; then
          read -r busnum < "$dev/busnum"
          read -r devnum < "$dev/devnum"
          ${pkgs.usbutils}/bin/usbreset "$(printf '/dev/bus/usb/%03d/%03d' "$busnum" "$devnum")" 2>/dev/null || true
        fi
        if [ -w "$dev/authorized" ]; then
          printf '0\n' > "$dev/authorized"
          sleep 1
          printf '1\n' > "$dev/authorized"
        fi
        sleep 1
        break
      fi
    done

    ${pkgs.systemd}/bin/systemctl start dlm.service
  '';
in
{
  imports = [
    ../../modules/monitors.nix
    inputs.nixos-hardware.nixosModules.framework-amd-ai-300-series
  ];

  # AMD GPU/SoC specific hardware configurations
  boot.initrd.kernelModules = [ "amdgpu" ];
  services.xserver.videoDrivers = [
    "amdgpu"
    "displaylink"
  ];

  # Pre-allocate 2 evdi virtual DRM cards at boot to avoid dynamic hot-creation races with Hyprland
  boot.extraModprobeConfig = ''
    options evdi initial_device_count=2
  '';

  # AMDGPU configuration for Ryzen AI 300 series (Strix Point / GFX1150).
  # Note: amdgpu.cwsr_enable=0 and amdgpu.mes=0 both break ring queue preemption and cause "AMD MES ring buffer full" deadlocks on GFX1150.
  # Panel Self Refresh (PSR) power state transitions are the true cause of hangs; amdgpu.dcdebugmask=0x10 mitigates PSR issues while keeping MES/CWSR operational.
  boot.kernelParams = [
    "amdgpu.dcdebugmask=0x10"
  ];

  monitors = [
    {
      name = "eDP-1";
      primary = false;
      width = 2880;
      height = 1920;
      # refreshRate = 120;
      refreshRate = 60;
      position = "0x0";
      scale = "1.60";
    }
    { # austin desk monitor
       name = "DP-1";
       primary = true;
       width = 2560;
       height = 1440;
       refreshRate = 60;
       # position = "0x0";
       scale = "1.00";
    }
    {
      # Home desktop monitor (Dell G2724D)
      name = "DP-2";
      primary = false;
      width = 2560;
      height = 1440;
      refreshRate = 165;
      position = "auto";
      scale = "1";
    }
  ];

  networking.hostName = "dchan-laptop";

  # Prevent systemd-logind from suspending when booting or running with the lid closed on AC power or dock
  services.logind.settings.Login = {
    HandleLidSwitchExternalPower = "ignore";
    HandleLidSwitchDocked = "ignore";
  };

  # Enable Howdy facial recognition using the docked Logitech BRIO IR camera
  services.howdy = {
    enable = true;
    control = "sufficient";
    settings = {
      core = {
        # Allow Howdy to authenticate when the laptop lid is closed in clamshell mode
        abort_if_lid_closed = false;
      };
      video = {
        device_path = "/dev/v4l/by-id/usb-046d_Logitech_BRIO_04516010-video-index2";
      };
    };
  };

  # hardware = {
  #   nvidia = {
  #     # make sure correct Bus ID for system! Can run: lspci
  #     prime = {
  #       # sync.enable = true; # might be good when plugged into external monitor?
  #       nvidiaBusId = "PCI:1:0:0";
  #       intelBusId = "PCI:0:2:0";
  #     };
  #   };
  # };

  # fileSystems."/mnt/windows" = {
  #   device = "/dev/disk/by-label/windows";
  #   fsType = "ntfs3";
  #   options = [ "rw" "uid=1000" "gid=100" "fmask=0022" "dmask=0022" "nofail" ];
  # Enable USB autosuspend for the Framework Storage Expansion Card to reduce heat and power draw
  services.udev.extraRules = ''
    # Enable autosuspend on the parent Framework Storage Expansion USB device
    ACTION=="add|change", SUBSYSTEM=="usb", ATTRS{idVendor}=="32ac", ATTRS{idProduct}=="0005", ATTR{power/control}="auto"

    # Configure power management for the SCSI disk backing the USB device
    ACTION=="add|change", SUBSYSTEM=="scsi", ATTRS{idVendor}=="32ac", ATTRS{idProduct}=="0005", ATTR{power/control}="auto", ATTR{power/autosuspend_delay_ms}="2000"
    ACTION=="add|change", SUBSYSTEM=="scsi_disk", ATTRS{idVendor}=="32ac", ATTRS{idProduct}=="0005", ATTR{manage_runtime_start_stop}="1", ATTR{manage_system_start_stop}="1"

    # Disable USB autosuspend for the Logitech BRIO and monitor USB hub while on AC power
    ACTION=="add|change", SUBSYSTEM=="usb", ATTR{idVendor}=="046d", ATTR{idProduct}=="085e", RUN+="${brioUsbPowerScript}"
    ACTION=="add|change", SUBSYSTEM=="usb", ATTR{idVendor}=="0bda", ATTR{idProduct}=="0411", RUN+="${brioUsbPowerScript}"
    ACTION=="add|change", SUBSYSTEM=="usb", ATTR{idVendor}=="0bda", ATTR{idProduct}=="5411", RUN+="${brioUsbPowerScript}"
    ACTION=="change", SUBSYSTEM=="power_supply", KERNEL=="ACAD", RUN+="${brioUsbPowerScript}"

    # Disable USB autosuspend for the Plugable UD-6950PDZ DisplayLink controller and its parent USB 3.1 hub
    ACTION=="add|change", SUBSYSTEM=="usb", ATTR{idVendor}=="17e9", ATTR{idProduct}=="6011", ATTR{power/control}="on"
    ACTION=="add|change", SUBSYSTEM=="usb", ATTR{idVendor}=="2109", ATTR{idProduct}=="0822", ATTR{power/control}="on"
  '';

  environment.systemPackages = [
    resetBrioHub
    resetDisplayLink
  ];

  # Allow hypridle and manual recovery scripts to reset USB hubs / DisplayLink without a password
  security.sudo.extraRules = [
    {
      users = [ userSettings.username ];
      commands = [
        {
          command = "/run/current-system/sw/bin/reset-brio-hub";
          options = [ "NOPASSWD" ];
        }
        {
          command = "/run/current-system/sw/bin/reset-displaylink";
          options = [ "NOPASSWD" ];
        }
      ];
    }
  ];

  # Tailscale client for remote access to dchan-homelab and home LAN (192.168.1.0/24)
  # After rebuild, run once: sudo tailscale up --accept-routes
  services.tailscale = {
    enable = true;
    useRoutingFeatures = "client";
  };
  networking.firewall.trustedInterfaces = [ "tailscale0" ];
}

