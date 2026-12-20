#!/bin/sh
# New actual delivery: isolated secure namespace + original private service, no host route/listener.
set -eu
test "$(id -u)" -ne 0
test "$#" -eq 4
outer=$(readlink /proc/self/ns/net)
export AMADEUS_NS_PARENT="$outer"
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec unshare -Urn sh -ec '
    test "$(readlink /proc/self/ns/net)" != "$AMADEUS_NS_PARENT"
    test "$(ip -o link show | wc -l)" -eq 1
    test -z "$(ip -4 route show table main)"
    ip link set lo up
    ip link add p9test0 type dummy
    ip address add 10.77.75.2/32 dev p9test0
    ip address add 10.77.75.3/32 dev p9test0
    ip address add 10.77.75.4/32 dev p9test0
    ip link set p9test0 up
    exec unshare --map-user=1000 --map-group=1000 python3 -I -B "$1" "$2" "$3" "$4" "$5"
' sh "$here/p9_private_setup_namespace_smoke.py" "$1" "$2" "$3" "$4"
