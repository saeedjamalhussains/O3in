#!/bin/sh
# Install O3in for the current user (no root): app in ~/.local/share/o3in, launcher in the app menu.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
dest="${XDG_DATA_HOME:-$HOME/.local/share}/o3in"
bin="$HOME/.local/bin"
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
icons="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"

rm -rf "$dest"
mkdir -p "$dest" "$bin" "$apps" "$icons"
cp -R "$here"/. "$dest"/
ln -sf "$dest/o3in" "$bin/o3in"
cp "$here/o3in.png" "$icons/o3in.png"
sed "s|^Exec=.*|Exec=$dest/o3in|" "$here/o3in.desktop" > "$apps/o3in.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" || true
echo "Installed. Open O3in from your app menu, or run: o3in"
echo "The window needs WebKitGTK (e.g. 'sudo apt install gir1.2-webkit2-4.1'); without it O3in opens in your browser."
