#!/bin/sh
set -eu
test "$(id -u)" -ne 0
test "$#" -eq 2
export AMADEUS_NS_PARENT="$(readlink /proc/self/ns/net)"
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec unshare -Urn sh -ec '
    test "$(readlink /proc/self/ns/net)" != "$AMADEUS_NS_PARENT"
    test "$(ip -o link show | wc -l)" -eq 1
    test -z "$(ip -4 route show table main)"
    ip link set lo up
    ip link add p9test0 type dummy
    for octet in 2 3 4; do ip address add "10.77.77.$octet/32" dev p9test0; done
    ip link set p9test0 up
    exec unshare --map-user=1000 --map-group=1000 python3 -I -B "$1" "$2" "$3"
' sh "$here/p9_private_lifecycle_smoke.py" "$1" "$2"
