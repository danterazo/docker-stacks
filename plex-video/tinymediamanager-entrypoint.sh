#!/bin/sh
set -eu

exec 9>/dev/null
export BASH_XTRACEFD=9
: "${TMM_PASSWORD:?TMM_PASSWORD is required}"
export PASSWORD="${TMM_PASSWORD}"
unset TMM_PASSWORD

exec /usr/local/bin/startup.sh "$@"
