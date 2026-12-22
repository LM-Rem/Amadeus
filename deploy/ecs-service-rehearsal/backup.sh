#!/bin/sh
# Stop first; append-only local backup and separate latest trusted checkpoint.
set -eu
umask 077
export LC_ALL=C
unit=amadeus-ecs45.service
base=/var/lib/private/amadeus-ecs45
db=rehearsal.sqlite3
[ "$(id -u)" = 0 ] && [ "$(systemctl show -p LoadState --value "$unit")" = loaded ] && [ "$(systemctl show -p ActiveState --value "$unit")" = inactive ] || { echo 'stop the installed unit before backup' >&2; exit 1; }
# This installed rehearsal has no automatic start, socket activation, or timer.
gate=/opt/amadeus-ecs45/check_web_restore.py
anchors=/root/amadeus-ecs45-anchors
copies=/root/amadeus-ecs45-backups
for d in "$anchors" "$copies"; do
    if [ -e "$d" ] || [ -L "$d" ]; then
        [ ! -L "$d" ] && [ "$(stat -c '%u:%a:%F' "$d")" = '0:700:directory' ] || exit 1
    else mkdir -m 0700 "$d"; fi
done
stamp=$(mktemp -d "$anchors/checkpoint.XXXXXXXX")
copy="$copies/${stamp##*/}"
mkdir -m 0700 "$copy"
python3 -I -B "$gate" record --db "$base/$db" --trusted-stopped-source >"$stamp/checkpoint.json"
for f in "$db" "$db.sync.sqlite3"; do cp -- "$base/$f" "$copy/$f"; done
python3 -I -B "$gate" check --db "$copy/$db" --checkpoint "$stamp/checkpoint.json"
# Capture is not a restoration, a remote backup, or proof this is the latest checkpoint forever.
printf 'Inspection copy: %s\nTrusted checkpoint: %s\n' "$copy/$db" "$stamp/checkpoint.json"
