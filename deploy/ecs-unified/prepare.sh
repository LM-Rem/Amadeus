#!/bin/sh
# Only stage two manual units. Never start, restart, enable, stop, open a port or configure egress.
set -eu
umask 077
[ "$(id -u)" = 0 ] || { echo 'staging requires the operator on the intended ECS' >&2; exit 1; }
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
app=/opt/amadeus-unified60
cfg=/etc/amadeus-unified60
pin=816106f08da15cbaebafdf31f20252f43295291e11202c1d134aa2890721f3fe
# Run only after independent verification of the outer ZIP extracted into a new root-owned directory.
[ "$(stat -c '%u:%a' "$src")" = '0:700' ] || { echo 'stage must be a private root-owned directory' >&2; exit 1; }
for p in "$app" "$cfg" /var/lib/amadeus-unified60 /var/lib/private/amadeus-unified60 /root/amadeus-unified60-backups /root/amadeus-unified60-anchors; do
    [ ! -e "$p" ] && [ ! -L "$p" ] || { echo 'existing ECS60 path; no replacement' >&2; exit 1; }
done
for u in amadeus-unified60.service amadeus-unified60-init.service; do
    for dir in /etc/systemd/system /run/systemd/system /usr/lib/systemd/system; do
        [ ! -e "$dir/$u" ] && [ ! -L "$dir/$u" ] && [ ! -e "$dir/$u.d" ] && [ ! -L "$dir/$u.d" ] || exit 1
    done
    [ "$(systemctl show -p LoadState --value "$u")" = 'not-found' ] || exit 1
done
! getent passwd amadeus-u60 >/dev/null || { echo 'unexpected existing service user' >&2; exit 1; }
command -v openssl >/dev/null; command -v ss >/dev/null
listeners=$(ss -H -ltn 'sport = :18760')
[ -z "$listeners" ] || { echo 'chosen loopback port is occupied' >&2; exit 1; }
printf '%s  %s\n' "$pin" "$src/Amadeus-Unified-Loopback.zip" | sha256sum -c >/dev/null
/usr/bin/python3 -I -B -c 'import sys; assert sys.version_info >= (3, 11)'
systemd-analyze verify "$src/amadeus-unified60.service" "$src/amadeus-unified60-init.service"
mkdir -m 0755 "$app" "$app/tools" "$app/releases"
mkdir -m 0700 "$cfg" /root/amadeus-unified60-anchors
printf '%s\n' '{"format":"ecs60-no-checkpoint"}' > /root/amadeus-unified60-anchors/latest.json
install -m 0644 /dev/null "$app/maintenance.lock"
for f in __init__.py build_web_unified.py build_web_host_candidate.py check_web_restore.py; do install -m 0644 "$src/tools/$f" "$app/tools/$f"; done
for f in ops.py service.py amadeus-unified60.service amadeus-unified60-init.service RUNBOOK.md; do install -m 0644 "$src/$f" "$app/$f"; done
/usr/bin/python3 -I -B "$app/ops.py" stage --bundle "$src/Amadeus-Unified-Loopback.zip" --sha "$pin"
/usr/bin/python3 -I -B "$app/ops.py" activate --sha "$pin" --expect none
openssl rand -hex 32 > "$cfg/password"
openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj /CN=127.0.0.1 -addext subjectAltName=IP:127.0.0.1 -keyout "$cfg/key.pem" -out "$cfg/cert.pem" 2>"$cfg/generation.log"
for u in amadeus-unified60.service amadeus-unified60-init.service; do ln -s "$app/$u" "/etc/systemd/system/$u"; done
systemctl daemon-reload
printf '%s\n' 'Staged only. No listener, boot activation, provider credential or live-data restore.'
