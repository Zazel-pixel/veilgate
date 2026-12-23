#!/bin/sh
# macOS: double-click to install. Asks for the folder to protect for Claude Cowork.
cd "$(dirname "$0")"
folder=$(osascript -e 'try' -e 'POSIX path of (choose folder with prompt "Dossier à protéger pour Claude Cowork (Annuler pour aucun)")' -e 'end try' 2>/dev/null || true)
if [ -n "$folder" ]; then
  ./install.sh --root "$folder"
else
  ./install.sh
fi
echo
echo "Installation terminée. Vous pouvez fermer cette fenêtre."
