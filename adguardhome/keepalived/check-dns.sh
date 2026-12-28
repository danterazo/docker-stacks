#!/bin/sh
case "$0" in
*/check-dns.sh | check-dns.sh) ;;
*)
	printf 'Run this healthcheck with sh; do not source it\n' >&2
	return 1
	;;
esac
set -eu

address=${1:?A local DNS address is required}
expected=192.0.2.200
answer=$(
	command timeout 3 nslookup -type=a health.dns.samskeyti.net "$address" 2>/dev/null |
		awk '/^Address: / { print $2 }' |
		tail -n 1
)

[ "$answer" = "$expected" ]
nc -z -w 1 "$address" 53
command timeout 3 wget -q -Y off -T 2 --spider "http://$address:3000/" >/dev/null 2>&1
