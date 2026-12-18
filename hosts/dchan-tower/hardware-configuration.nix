# Hardware Configuration Placeholder for dchan-tower
#
# Replace this file on the tower with the generated hardware config:
#   sudo nixos-generate-config --show-hardware-config > ~/.dotfiles/hosts/dchan-tower/hardware-configuration.nix
#
# If using LUKS disk encryption, make sure boot.initrd.luks.devices.* entries are included.

{ config, lib, pkgs, modulesPath, ... }:

{
  imports = [ ];

  boot.initrd.availableKernelModules = [ ];
  boot.initrd.kernelModules = [ ];
  boot.kernelModules = [ ];
  boot.extraModulePackages = [ ];

  fileSystems."/" = {
    device = "/dev/disk/by-label/nixos";
    fsType = "ext4";
  };
  swapDevices = [ ];
}
