#!/bin/sh
set -eu
cd "$(dirname "$0")"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
dest="$data/dropdock"
entry="$data/applications/app.dropdock.Desktop.desktop"
umask 077
mkdir -p "$dest/ui" "$data/applications"
uv venv --allow-existing --python /usr/bin/python3 "$dest/.venv"
uv pip sync --python "$dest/.venv/bin/python" requirements.txt
install -m 644 downloads.py duplicates.py engine.py file_history.py legacy.py sorter.py LICENSE README.md README.ru.md requirements.txt "$dest/"
install -m 755 dropdock.py "$dest/"
install -m 644 ui/* "$dest/ui/"
"$dest/.venv/bin/python" "$dest/engine.py" --sites >/dev/null
cat > "$entry" <<DESKTOP
[Desktop Entry]
Type=Application
Name=DropDock
Comment=Download files and albums and sort local photos and videos
Comment[ru]=Загрузка файлов и альбомов, сортировка фото и видео
Exec="$dest/.venv/bin/python" -E -s -B "$dest/dropdock.py"
Icon=$dest/ui/logo.svg
Terminal=false
StartupWMClass=app.dropdock.Desktop
Categories=Network;FileTransfer;
Keywords=Загрузки;Скачать;RedGIFs;Cyberdrop;Downloader;
DESKTOP
desktop-file-validate "$entry"
