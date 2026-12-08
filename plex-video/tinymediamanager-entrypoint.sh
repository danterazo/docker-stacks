#!/bin/sh
set -eu

exec 9>/dev/null
export BASH_XTRACEFD=9
: "${TMM_PASSWORD:?TMM_PASSWORD is required}"
export PASSWORD="${TMM_PASSWORD}"
unset TMM_PASSWORD

original_startup=/usr/local/bin/startup.sh
patched_startup=/tmp/tinymediamanager-startup.sh

sed \
  's|^chown -R "${USER_ID}":"${GROUP_ID}" /app /data /dev/stdout$|chown "${USER_ID}":"${GROUP_ID}" /app\
chown -R "${USER_ID}":"${GROUP_ID}" /data /app/.vnc /dev/stdout|' \
  "${original_startup}" > "${patched_startup}"

grep -qF 'chown "${USER_ID}":"${GROUP_ID}" /app' "${patched_startup}"

/usr/local/bin/enforce-tmm-no-thumbs.py --data-root /data/data
if grep -qF \
  'chown -R "${USER_ID}":"${GROUP_ID}" /app /data /dev/stdout' \
  "${patched_startup}"; then
  echo 'failed to patch TinyMediaManager startup ownership' >&2
  exit 1
fi

chmod 0700 "${patched_startup}"
exec "${patched_startup}" "$@"
