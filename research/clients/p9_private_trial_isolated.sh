#!/bin/sh
# No host network changes. A failed scope or namespace check aborts before any bind.
set -eu
test "$(id -u)" -ne 0
test "$#" -eq 2
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
package=$(realpath -- "$1")
digest=$2
export AMADEUS_PARENT_NETNS="$(readlink /proc/self/ns/net)"
exec unshare -Urn sh -ec '
    test "$(readlink /proc/self/ns/net)" != "$AMADEUS_PARENT_NETNS"
    test "$(ip -o link show | wc -l)" -eq 1
    test -z "$(ip -4 route show table main)"
    ip link set lo up
    ip link add p9test0 type dummy
    ip address add 10.77.69.2/32 dev p9test0
    ip address add 10.77.69.3/32 dev p9test0
    ip address add 10.77.69.4/32 dev p9test0
    ip link set p9test0 up
    exec unshare --map-user=1000 --map-group=1000 python3 -I -B "$1" --bundle "$2" --sha256 "$3"
' sh "$here/p9_private_trial_smoke.py" "$package" "$digest"
