{ config, pkgs, userSettings, ... }:

let
  pythonEnv = pkgs.python3.withPackages (ps: [
    ps.google-api-python-client
    ps.google-auth
  ]);

  calSyncBin = pkgs.writeShellScriptBin "cal-sync" ''
    exec ${pythonEnv}/bin/python3 ${./cal-sync/cal-sync.py} "$@"
  '';
in
{
  # Expose `cal-sync` CLI for manual runs and `--dry-run` checks
  environment.systemPackages = [ calSyncBin ];

  # Config & credentials directory owned by user so secrets can be copied over SSH
  systemd.tmpfiles.rules = [
    "d /var/lib/cal-sync 0750 ${userSettings.username} users -"
  ];

  systemd.services.cal-sync = {
    description = "Sync multiple source calendars into unified Google Calendar";
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    serviceConfig = {
      Type = "oneshot";
      User = userSettings.username;
      Slice = "compute.slice";
      ExecStart = "${calSyncBin}/bin/cal-sync";
    };
  };

  systemd.timers.cal-sync = {
    description = "Run unified calendar sync every 10 minutes";
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = "*:0/10";
      Persistent = true;
    };
  };
}
