#!/usr/bin/env bash
set -euo pipefail

stack_dir=${1:?stack directory required}
webhook=$(sed -n 's/^HA_GLUETUN_WEBHOOK_URL=//p' "$stack_dir/.secrets" | tail -1)
if [[ -z $webhook ]]; then
  echo "HA_GLUETUN_WEBHOOK_URL is missing from $stack_dir/.secrets" >&2
  exit 1
fi

public_ip=$(/usr/bin/docker exec gluetun cat /tmp/gluetun/ip)
if ! [[ $public_ip =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
  echo "Gluetun did not provide a valid public IPv4 address" >&2
  exit 1
fi

location=
for endpoint in \
  "https://ipinfo.io/$public_ip/json" \
  "https://ipwho.is/$public_ip" \
  "https://ipapi.co/$public_ip/json/"; do
  if location=$(/usr/bin/curl --fail --silent --show-error --max-time 15 "$endpoint") \
    && /usr/bin/jq -e '
      .ip
      and (.country_code // .country)
      and (.city // .region)
      and ((.latitude // (try (.loc | split(",")[0] | tonumber) catch null)) != null)
      and ((.longitude // (try (.loc | split(",")[1] | tonumber) catch null)) != null)
    ' >/dev/null <<<"$location"; then
    break
  fi
  location=
done
if [[ -z $location ]]; then
  echo "Public IP geolocation failed on all providers" >&2
  exit 1
fi

location=$(/usr/bin/jq -c '
  {
    ip,
    city,
    region,
    country: (.country_code // .country),
    country_name: (
      if (.country | type) == "string" then
        .country
      elif (.country_name? | type) == "string" then
        .country_name
      else
        .country
      end
    ),
    latitude: (.latitude // (try (.loc | split(",")[0] | tonumber) catch null)),
    longitude: (.longitude // (try (.loc | split(",")[1] | tonumber) catch null))
  }
' <<<"$location")
payload=$(/usr/bin/jq -c --arg target "${stack_dir##*/}" '. + {target: $target}' <<<"$location")
/usr/bin/curl --fail --silent --show-error --max-time 20 \
  -H 'Content-Type: application/json' \
  --data-binary "$payload" \
  "$webhook"
