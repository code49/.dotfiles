{ config, pkgs, systemSettings, ... }:

{
  # ---------- SMART HOME RESOURCE ISOLATION ---------- #
  # Prioritize Home Assistant & ESPHome CPU and disk I/O over batch compute jobs
  systemd.slices."smart-home" = {
    description = "Smart Home Services Slice (Home Assistant & ESPHome)";
    sliceConfig = {
      CPUWeight = 200;
      IOWeight = 200;
      MemoryHigh = "4G";
    };
  };

  # Ensure persistent config and local backup directories exist
  systemd.tmpfiles.rules = [
    "d /var/lib/home-assistant/config 0755 root root -"
    "d /var/lib/esphome/config 0755 root root -"
    "d /var/lib/music-assistant/data 0755 root root -"
    "d /var/backups/home-assistant 0750 root root -"
  ];

  # ---------- OCI CONTAINERS (DOCKER) ---------- #
  virtualisation.oci-containers.containers = {
    home-assistant = {
      image = "ghcr.io/home-assistant/home-assistant:stable";
      autoStart = true;
      volumes = [
        "/var/lib/home-assistant/config:/config"
        "/etc/localtime:/etc/localtime:ro"
      ];
      environment = {
        TZ = systemSettings.timezone;
      };
      extraOptions = [
        "--network=host"
      ];
    };

    esphome = {
      image = "ghcr.io/esphome/esphome:stable";
      autoStart = true;
      volumes = [
        "/var/lib/esphome/config:/config"
        "/etc/localtime:/etc/localtime:ro"
      ];
      environment = {
        TZ = systemSettings.timezone;
      };
      extraOptions = [
        "--network=host"
      ];
    };

    music-assistant = {
      image = "ghcr.io/music-assistant/server:latest";
      autoStart = true;
      volumes = [
        "/var/lib/music-assistant/data:/data"
        "/etc/localtime:/etc/localtime:ro"
      ];
      environment = {
        TZ = systemSettings.timezone;
      };
      extraOptions = [
        "--network=host"
      ];
    };
  };

  # Bind OCI container services to the prioritized smart-home slice
  systemd.services.docker-home-assistant.serviceConfig.Slice = "smart-home.slice";
  systemd.services.docker-esphome.serviceConfig.Slice = "smart-home.slice";
  systemd.services.docker-music-assistant.serviceConfig.Slice = "smart-home.slice";

  # ---------- LOCAL DISCOVERY & FIREWALL ---------- #
  # mDNS for local device discovery (Govee, Matter, ESPHome, Google Cast)
  services.avahi = {
    enable = true;
    nssmdns4 = true;
    openFirewall = true;
  };

  networking.firewall = {
    allowedTCPPorts = [
      8123 # Home Assistant web UI & webhooks
      6052 # ESPHome dashboard
      5580 # Matter server (if added later)
      8095 # Music Assistant web UI & API
      8097 # Music Assistant Cast audio stream server
    ];
    allowedUDPPorts = [
      4001 # Govee Lights Local discovery
      4002 # Govee Lights Local replies
      4003 # Govee Lights Local control
      5353 # mDNS
    ];
  };

  # ---------- DAILY AUTOMATED BACKUPS ---------- #
  systemd.services.home-assistant-backup = {
    description = "Daily backup of Home Assistant and ESPHome configs";
    serviceConfig = {
      Type = "oneshot";
      Slice = "smart-home.slice";
    };
    path = [ pkgs.gnutar pkgs.gzip pkgs.findutils pkgs.coreutils ];
    script = ''
      set -euo pipefail
      timestamp="$(date +%Y%m%d-%H%M%S)"
      archive="/var/backups/home-assistant/ha-config-$timestamp.tar.gz"

      tar -czf "$archive" \
        -C /var/lib \
        home-assistant/config \
        esphome/config

      # Copy to the 1 TB SATA scratch/backup SSD when mounted
      if [ -d /mnt/compute ]; then
        mkdir -p /mnt/compute/backups/home-assistant
        cp "$archive" /mnt/compute/backups/home-assistant/
        find /mnt/compute/backups/home-assistant -name "ha-config-*.tar.gz" -mtime +30 -delete
      fi

      # Keep 14 days of local NVMe backups
      find /var/backups/home-assistant -name "ha-config-*.tar.gz" -mtime +14 -delete
    '';
  };

  systemd.timers.home-assistant-backup = {
    description = "Run Home Assistant config backup daily at 03:30";
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = "*-*-* 03:30:00";
      Persistent = true;
    };
  };
}
