#!/bin/sh
# Install O3in for the current user (no root): app in ~/.local/share/o3in, launcher in the app menu.
#   ./install.sh              install or update
#   ./install.sh --uninstall  remove it again (your downloads are kept)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
data="${XDG_DATA_HOME:-$HOME/.local/share}"
dest="$data/o3in"
bin="$HOME/.local/bin"
apps="$data/applications"
icons="$data/icons/hicolor/256x256/apps"

refresh_menus() {
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" 2>/dev/null || true
    command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "$data/icons/hicolor" 2>/dev/null || true
}

if [ "${1:-}" = "--uninstall" ]; then
    rm -rf "$dest"
    rm -f "$apps/o3in.desktop" "$icons/o3in.png"
    [ -L "$bin/o3in" ] && rm -f "$bin/o3in"
    refresh_menus
    echo "O3in removed. Files you downloaded are still in your Downloads folder."
    exit 0
fi

if [ ! -x "$here/o3in" ]; then
    echo "install.sh must be run from the extracted o3in folder." >&2
    exit 1
fi

mkdir -p "$bin" "$apps" "$icons"
if [ "$here" != "$dest" ]; then
    # Copy to a temporary folder first, so a failed copy never leaves a half-installed app.
    tmp="$dest.new.$$"
    rm -rf "$tmp"
    cp -R "$here"/. "$tmp"/
    rm -rf "$dest"
    mv "$tmp" "$dest"
fi
ln -sf "$dest/o3in" "$bin/o3in"
cp "$dest/o3in.png" "$icons/o3in.png"
sed -e "s|^Exec=.*|Exec=\"$dest/o3in\"|" -e "s|^TryExec=.*|TryExec=$dest/o3in|" "$dest/o3in.desktop" > "$apps/o3in.desktop"
chmod 644 "$apps/o3in.desktop"
refresh_menus

echo "Installed. Open O3in from your app menu, or run: o3in"
case ":$PATH:" in *":$bin:"*) ;; *) echo "(To run 'o3in' from a terminal, add $bin to your PATH.)" ;; esac
if "$dest/o3in" --o3in-check-window >/dev/null 2>&1; then :; else
    echo "Note: the O3in window needs WebKitGTK. Install it with one of:"
    echo "  Ubuntu/Debian:  sudo apt install gir1.2-webkit2-4.1"
    echo "  Fedora:         sudo dnf install webkit2gtk4.1"
    echo "  Arch:           sudo pacman -S webkit2gtk-4.1"
    echo "Until then, O3in opens in your web browser instead."
fi
