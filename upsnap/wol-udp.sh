#!/bin/sh
set -eu
mac=${1:?MAC required}
mode=${2:-192.168.255.255}
tmp=$(mktemp /app/pb_data/.wol-packet.XXXXXX)
trap 'rm -f "$tmp"' EXIT HUP INT TERM
awk -v mac="$mac" 'BEGIN { gsub(/[:-]/, "", mac); if (length(mac) != 12) exit 2; for (i = 0; i < 6; i++) printf "%c", 255; for (i = 0; i < 16; i++) for (j = 1; j <= 12; j += 2) { h = substr(mac, j, 2); a = index("0123456789ABCDEF", toupper(substr(h, 1, 1))) - 1; b = index("0123456789ABCDEF", toupper(substr(h, 2, 1))) - 1; printf "%c", a * 16 + b } }' > "$tmp"
length=$(wc -c < "$tmp" | tr -d ' ')
[ "$length" = 102 ] || { echo "bad magic-packet length: $length" >&2; exit 1; }
if [ "$mode" = both ]; then
	nc -b -u -w 1 192.168.255.255 9 < "$tmp"
	nc -b -u -w 1 192.168.20.10 9 < "$tmp"
else
	nc -b -u -w 1 "$mode" 9 < "$tmp"
fi
