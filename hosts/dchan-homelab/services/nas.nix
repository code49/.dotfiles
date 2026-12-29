# Deferred NAS & ZFS Configuration (4x SATA HDDs)
#
# Enable this module in hosts/dchan-homelab/configuration.nix after:
#   1. Wiping old Synology signatures with `wipefs -a` and checking SMART health.
#   2. Creating the ZFS pool via `/dev/disk/by-id/` (RAIDZ1 or RAIDZ2).
#   3. Generating a unique 8-hex-char hostId: `head -c4 /dev/urandom | od -A none -t x4`

{ config, pkgs, ... }:

{
  # Pin to the latest Linux kernel compatible with ZFS on nixos-unstable
  boot.kernelPackages = config.boot.zfs.package.latestCompatibleLinuxPackages;
  boot.supportedFilesystems = [ "zfs" ];

  # Cap ZFS ARC at 8 GB so it does not starve the 16 GB compute slice
  boot.kernelParams = [
    "zfs.zfs_arc_max=8589934592"
  ];

  # Replace with a unique 8-character hex ID before enabling ZFS
  networking.hostId = "00000000";

  services.zfs = {
    autoScrub = {
      enable = true;
      interval = "monthly";
    };
    trim.enable = true;
  };

  # Import pool automatically at boot once created (replace "tank" with pool name)
  # boot.zfs.extraPools = [ "tank" ];

  # ---------- SAMBA FILE SHARING ---------- #
  services.samba = {
    enable = true;
    openFirewall = true;
    settings = {
      global = {
        "workgroup" = "WORKGROUP";
        "server string" = "dchan-homelab";
        "netbios name" = "dchan-homelab";
        "security" = "user";
        "hosts allow" = "192.168. 100.64.0.0/10 127.0.0.1 localhost";
        "hosts deny" = "0.0.0.0/0";
      };
      # Uncomment after creating the ZFS dataset:
      # "nas" = {
      #   "path" = "/tank/nas";
      #   "browseable" = "yes";
      #   "read only" = "no";
      #   "guest ok" = "no";
      #   "create mask" = "0644";
      #   "directory mask" = "0755";
      #   "force user" = "dchan";
      # };
    };
  };
}
