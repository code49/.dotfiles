{
  inputs,
  config,
  pkgs,
  systemSettings,
  userSettings,
  ...
}:

{
  imports = [
    ../../modules/monitors.nix
  ];

  networking.hostName = "dchan-tower";

  # ---------- NVIDIA GPU CONFIGURATION ---------- #

  # Load NVIDIA kernel modules early in initrd for Wayland KMS startup
  boot.initrd.kernelModules = [
    "nvidia"
    "nvidia_modeset"
    "nvidia_uvm"
    "nvidia_drm"
  ];

  services.xserver.videoDrivers = [ "nvidia" ];

  hardware.graphics = {
    enable = true;
    enable32Bit = true;
    extraPackages = with pkgs; [
      nvidia-vaapi-driver
    ];
  };

  hardware.nvidia = {
    modesetting.enable = true;
    powerManagement.enable = true;       # Preserves VRAM across suspend/resume on Wayland
    powerManagement.finegrained = false; # Desktop dGPU (finegrained is for Optimus laptops only)
    open = true;                         # Recommended for RTX 20-series (Turing) and newer; set false for GTX 10-series or older
    nvidiaSettings = true;
    package = config.boot.kernelPackages.nvidiaPackages.stable;
  };

  # NVIDIA + Wayland / Hyprland environment variables
  environment.sessionVariables = {
    LIBVA_DRIVER_NAME = "nvidia";
    __GLX_VENDOR_LIBRARY_NAME = "nvidia";
    NVD_BACKEND = "direct";
  };

  # Monitors are managed dynamically by Hyprland and monitor_profile_manager.py
  # (profiles save under hosts/dchan-tower/monitor_profiles/)
  monitors = [ ];
}
