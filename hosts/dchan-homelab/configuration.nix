{
  inputs,
  config,
  pkgs,
  systemSettings,
  userSettings,
  theme,
  ...
}:

{
  imports = [
    ./services/home-assistant.nix
    ./services/compute.nix
    ./services/cal-sync.nix
    # Uncomment once the 4x SATA HDD ZFS pool is ready:
    # ./services/nas.nix
  ];

  # ---------- HOST & BOOT ---------- #
  networking.hostName = "dchan-homelab";
  time.timeZone = systemSettings.timezone;
  i18n.defaultLocale = "en_US.UTF-8";

  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;

  # ---------- HEADLESS NETWORKING ---------- #
  networking.networkmanager.enable = false;
  networking.useDHCP = false;
  systemd.network = {
    enable = true;
    networks."10-lan" = {
      matchConfig.Name = "en* eth*";
      networkConfig = {
        DHCP = "ipv4";
        IPv6AcceptRA = true;
      };
    };
  };

  # ---------- TAILSCALE SUBNET ROUTER ---------- #
  # After first boot, run:
  #   sudo tailscale up --advertise-routes=192.168.1.0/24
  # Omit --accept-routes to prevent routing loops with the Raspberry Pi failover node.
  services.tailscale = {
    enable = true;
    useRoutingFeatures = "server";
  };

  # Optimize UDP GRO forwarding on enp6s0 for Tailscale subnet router throughput
  systemd.services.tailscale-udp-gro = {
    description = "Configure UDP GRO forwarding for Tailscale on enp6s0";
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    wantedBy = [ "multi-user.target" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "${pkgs.ethtool}/bin/ethtool -K enp6s0 rx-udp-gro-forwarding on rx-gro-list off";
    };
  };

  networking.firewall = {
    enable = true;
    checkReversePath = "loose";
    # Trust Tailscale and home LAN (enp6s0) so mDNS, Kasa broadcast, Govee Local,
    # Chromecast, and Music Assistant Spotify Connect ephemeral ports work cleanly.
    trustedInterfaces = [ "tailscale0" "enp6s0" ];
    allowedUDPPorts = [ config.services.tailscale.port ];
  };

  # ---------- REMOTE ACCESS (SSH) ---------- #
  services.openssh = {
    enable = true;
    settings = {
      PermitRootLogin = "no";
      PasswordAuthentication = false;
    };
  };

  # ---------- USER & SHELL ---------- #
  programs.zsh.enable = true;
  environment.shells = with pkgs; [ zsh ];
  users.defaultUserShell = pkgs.zsh;

  users.users.${userSettings.username} = {
    isNormalUser = true;
    description = userSettings.name;
    extraGroups = [ "wheel" "docker" ];
    openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINjTHdR+UkMUjy2trKYazfL+9mVTW1R3aUOEP36hGZf5 davidlechan@gmail.com"
    ];
  };

  home-manager = {
    backupFileExtension = "backup";
    useGlobalPkgs = true;
    useUserPackages = true;
    extraSpecialArgs = {
      inherit inputs;
      inherit userSettings;
      inherit theme;
    };
    users = {
      ${userSettings.username} = import ../../home/server.nix;
    };
  };

  # ---------- CONTAINERS (DOCKER) ---------- #
  virtualisation.docker = {
    enable = true;
    autoPrune = {
      enable = true;
      dates = "weekly";
    };
  };
  virtualisation.oci-containers.backend = "docker";

  # ---------- NIX & SYSTEM PACKAGES ---------- #
  nixpkgs.config.allowUnfree = true;
  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    trusted-users = [ "root" "@wheel" ];
  };
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };

  environment.systemPackages = with pkgs; [
    git
    vim
    helix
    tmux
    curl
    wget
    btop
    nvtopPackages.full
    pciutils
    usbutils
    smartmontools
    lm_sensors
    docker-compose
    tree
  ];

  system.stateVersion = "25.05";
}
