#!/bin/sh
case "$0" in
*/check-caddy.sh | check-caddy.sh | */check-service.sh | check-service.sh) ;;
*)
	printf 'Run this healthcheck with sh; do not source it\n' >&2
	return 1
	;;
esac
set -eu

nc -z -w 1 127.0.0.1 80
nc -z -w 1 127.0.0.1 443

if command -v openssl >/dev/null 2>&1; then
	tls_file=$(mktemp)
	trap 'rm -f "$tls_file"' EXIT HUP INT TERM
	command timeout 4 openssl s_client \
		-connect 127.0.0.1:443 \
		-servername id.samskeyti.net \
		-verify_return_error \
		-verify_hostname id.samskeyti.net \
		</dev/null >"$tls_file" 2>&1 || true
	grep -q 'Verify return code: 0 (ok)' "$tls_file"
else
	command timeout 4 wget -q -T 2 --spider https://id.samskeyti.net/
fi
