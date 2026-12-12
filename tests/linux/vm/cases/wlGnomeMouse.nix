# The helper, Linda's GNOME Shell extension installed for every user and turned on, as a package of
# Linda's installs and enables it, and gdbus, which asks the extension in the session.
{ pkgs, ... }:

let
  uuid = "linda@mudb0y.github.io";
  extension = pkgs.runCommand "linda-gnome-shell-extension" { } ''
    mkdir -p $out/share/gnome-shell/extensions
    cp -r ${../../../../linux/gnome-shell}/${uuid} $out/share/gnome-shell/extensions/${uuid}
  '';
in
{
  imports = [ ../keyd.nix ];
  environment.systemPackages = [
    extension
    pkgs.glib
  ];
  programs.dconf.profiles.user.databases = [
    { settings."org/gnome/shell".enabled-extensions = [ uuid ]; }
  ];
}
