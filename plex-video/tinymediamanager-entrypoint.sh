#!/bin/sh
set -eu

: "${TMM_PASSWORD:?TMM_PASSWORD is required}"
export PASSWORD="${TMM_PASSWORD}"
unset TMM_PASSWORD

exec /usr/local/bin/startup.sh "$@"
