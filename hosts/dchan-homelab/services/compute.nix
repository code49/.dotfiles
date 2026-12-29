{ config, pkgs, ... }:

{
  # ---------- HEADLESS NVIDIA GPU (RTX 2070 SUPER) ---------- #
  # Required by NixOS to install the NVIDIA driver even when xserver.enable = false
  services.xserver.videoDrivers = [ "nvidia" ];

  hardware.graphics.enable = true;

  hardware.nvidia = {
    modesetting.enable = true;
    powerManagement.enable = false;
    open = true;               # Recommended for RTX 20-series (Turing) and newer
    nvidiaSettings = false;    # Headless host
    nvidiaPersistenced = true; # Keeps GPU initialized for headless CUDA jobs
    package = config.boot.kernelPackages.nvidiaPackages.stable;
  };

  # Generates NVIDIA CDI specs so containers can share the GPU via:
  #   docker run --device=nvidia.com/gpu=all ...
  hardware.nvidia-container-toolkit.enable = true;

  # ---------- BATCH / CUDA COMPUTE CGROUP ISOLATION ---------- #
  # Reserves threads 0-4 on the 6c/12t Ryzen 5 3600 for host OS, Tailscale,
  # Home Assistant, and future NAS workloads.
  # Run ad-hoc compute jobs inside this slice:
  #   systemd-run --slice=compute.slice --pty <command>
  systemd.slices.compute = {
    description = "Capped Batch and CUDA Compute Slice";
    sliceConfig = {
      AllowedCPUs = "5-11";
      MemoryHigh = "14G";
      MemoryMax = "16G";
      CPUWeight = 50;
      IOWeight = 50;
    };
  };
}
