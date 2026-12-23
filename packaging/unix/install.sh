#!/bin/sh
# Install veilgate for the current user, without admin rights (macOS and Linux).
#   ./install.sh                      start at login only
#   ./install.sh --root ~/Cowork      also protect a folder for Claude Cowork
set -eu
here=$(cd "$(dirname "$0")" && pwd)
if [ "$(uname)" = "Darwin" ]; then
  dest="$HOME/Applications/veilgate"
else
  dest="${XDG_DATA_HOME:-$HOME/.local/share}/veilgate"
fi
mkdir -p "$(dirname "$dest")" "$HOME/.local/bin"
rm -rf -- "$dest.new"
cp -R "$here/veilgate" "$dest.new"
rm -rf -- "$dest"
mv "$dest.new" "$dest"
if [ "$(uname)" = "Darwin" ]; then
  # Unsigned build: lift the download quarantine so Gatekeeper lets it start.
  xattr -dr com.apple.quarantine "$dest" 2>/dev/null || true
fi
ln -sf "$dest/veilgate" "$HOME/.local/bin/veilgate"
"$dest/veilgate" setup "$@"
echo "veilgate is installed in $dest (command: ~/.local/bin/veilgate)."
