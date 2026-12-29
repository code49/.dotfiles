{ inputs, config, pkgs, lib, userSettings, theme, ... }:

{
  imports = [
    ./helix/helix.nix
    ./starship/starship.nix
    ./btop/btop.nix
  ];

  home.username = userSettings.username;
  home.homeDirectory = "/home/${userSettings.username}";
  home.stateVersion = "25.05";

  home.packages = with pkgs; [
    zoxide
    fzf
    ripgrep
    fd
    jq
    zip
    unzip
  ];

  programs.zsh = {
    enable = true;

    shellAliases = {
      ls = "ls -a1";
      ".." = "cd ..";
      "rmv" = "rm -v";
      "b" = "btop";
      "n" = "nvtop";
    };

    initContent = ''
      alias ssh="command ssh"
    '';

    envExtra = ''
      eval "$(zoxide init --cmd cd zsh)"
    '';
  };

  programs.git = {
    enable = true;
    settings = {
      user.name = userSettings.name;
      user.email = "davidlechan@gmail.com";
      init.defaultBranch = "master";
    };
  };

  programs.home-manager.enable = true;
}
