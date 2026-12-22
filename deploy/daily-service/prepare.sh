#!/bin/sh
# Future operator staging only; not invoked by the builder. No auto-start, restart, enable, account or network changes.
set -eu
umask 077
[ "$(id -u)" = 0 ] || exit 1
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
[ "$(stat -c '%u:%a' "$src")" = '0:700' ] || { echo "private root-owned fresh extraction required"; exit 1; }
app=/opt/amadeus-daily79; cfg=/etc/amadeus-daily79; anchors=/etc/amadeus-daily79-anchors
for d in "$app" "$cfg" "$anchors" /var/lib/amadeus-daily79 /root/amadeus-daily79-backups; do
    [ ! -e "$d" ] && [ ! -L "$d" ] || { echo "refusing an existing directory"; exit 1; }
done
getent passwd amadeus-d79 >/dev/null && getent group amadeus-d79 >/dev/null || { echo "separate static service user/group required"; exit 1; }
for u in amadeus-daily79.service amadeus-daily79-init.service; do
    [ "$(systemctl show -p LoadState --value "$u")" = not-found ] || exit 1
    for d in /etc/systemd/system /run/systemd/system /usr/lib/systemd/system; do
        for n in "$d/$u" "$d/$u.d"; do [ ! -e "$n" ] && [ ! -L "$n" ] || exit 1; done
    done
done
command -v ss >/dev/null; [ -z "$(ss -H -ltn 'sport = :18779')" ] || exit 1
/usr/bin/python3 -I -S -B -c 'import sys;assert sys.version_info >= (3,11)'
(cd "$src" && sha256sum -c runtime.sha256)
systemd-analyze verify "$src/amadeus-daily79.service" "$src/amadeus-daily79-init.service"
mkdir -m 0755 "$app" "$app/releases" "$app/tools"
mkdir -m 0700 "$cfg" "$anchors"
printf '%s\n' '{"format":"amadeus-daily79-initial-floor"}' > "$anchors/latest.json"
install -m 0644 /dev/null "$app/maintenance.lock"
for f in ops60.py ops79.py service79.py amadeus-daily79.service amadeus-daily79-init.service amadeus-daily79-text.conf.example RUNBOOK.md; do install -m 0644 "$src/$f" "$app/$f"; done
for f in __init__.py build_web_unified.py build_web_host_candidate.py check_web_restore.py daily_bundle79.py; do install -m 0644 "$src/tools/$f" "$app/tools/$f"; done
pin=$(cut -d ' ' -f 1 "$src/runtime.sha256")
/usr/bin/python3 -I -S -B "$app/ops79.py" stage --bundle "$src/Amadeus-Daily-Runtime.zip" --sha "$pin"
/usr/bin/python3 -I -S -B "$app/ops79.py" activate --sha "$pin" --expect none
for u in amadeus-daily79.service amadeus-daily79-init.service; do ln -s "$app/$u" "/etc/systemd/system/$u"; done
systemctl daemon-reload
echo 'Staged only. No credentials generated, service start, provider call, public route or live DB change.'
