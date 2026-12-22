#!/bin/sh
# Stage a new synthetic instance only. Never start or enable the service.
set -eu
umask 077
[ "$(id -u)" = 0 ] || { echo "run on the rehearsal server as root" >&2; exit 1; }
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
app=/opt/amadeus-ecs45
conf=/etc/amadeus-ecs45
unit=/etc/systemd/system/amadeus-ecs45.service
for p in "$app" "$conf" "$unit" /run/systemd/system/amadeus-ecs45.service /usr/lib/systemd/system/amadeus-ecs45.service /var/lib/amadeus-ecs45 /var/lib/private/amadeus-ecs45; do
    if [ -e "$p" ] || [ -L "$p" ]; then echo "existing ECS45 installation or state: stop; do not overwrite" >&2; exit 1; fi
done
systemctl show --property=LoadState --value amadeus-ecs45.service | grep -qx not-found
command -v openssl >/dev/null
command -v curl >/dev/null
command -v ss >/dev/null
[ -z "$(ss -H -ltn 'sport = :18767')" ] || { echo 'test port is in use; leaving service unchanged' >&2; exit 1; }
/usr/bin/python3 -I -B -c "import sys; assert sys.version_info >= (3, 11)"
systemd-analyze verify "$here/amadeus-ecs45.service"
# Atomic mkdir without -p reserves each new path. A partial setup is not retried automatically.
mkdir -m 0755 "$app"
mkdir -m 0700 "$conf"
python3 -I -B "$here/build_web_host_candidate.py" check "$here/Amadeus-Web-Host-Candidate.zip" --sha256 16459ab019ceee6ec77906dfab3c32eeffa742a7d6d90db02b06855b47acd714 --extract "$app/frozen" >/dev/null
find "$app/frozen" -type d -exec chmod 0755 '{}' +
find "$app/frozen" -type f -exec chmod 0644 '{}' +
for f in service.py probe.py check_web_restore.py backup.sh; do install -m 0644 "$here/$f" "$app/$f"; done
openssl rand -hex 32 >"$conf/password"
openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj /CN=127.0.0.1 -addext subjectAltName=IP:127.0.0.1 -keyout "$conf/key.pem" -out "$conf/cert.pem" 2>"$conf/cert-generation.log"
install -m 0644 "$here/amadeus-ecs45.service" "$app/amadeus-ecs45.service"
ln -s "$app/amadeus-ecs45.service" "$unit"
systemctl daemon-reload
echo 'Staged only. No listener or boot activation. Inspect the unit before manual start.'
