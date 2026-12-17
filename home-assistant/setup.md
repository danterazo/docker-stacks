# Home Assistant Stack

LXC 124 runs this stack on **Cerulean** with Home Assistant and Matter.js on host networking.

## First Deployment

As `dante`:

```bash
cd /docker/home-assistant
mkdir -p data/homeassistant data/matter
docker compose config --quiet
docker compose pull
docker compose up -d
```

Do not overwrite existing `data/`. It contains Home Assistant state, dashboard YAML, `.storage`, the recorder database, secrets, and Matter fabric keys. The complete directory is ignored and must not be committed or published.

For topology, Matter onboarding, Energy, MCP, UPS, and verification guidance, use the canonical Home Assistant operations note in `/configs/ai/home-assistant.md`.

## Routine Checks

```bash
cd /docker/home-assistant
docker compose ps
curl --fail http://192.168.30.124:8123/
curl --fail https://home.samskeyti.net/
docker inspect --format '{{.State.Health.Status}}' matter-server
```

## JetKVM MQTT

The `mqtt` service runs Mosquitto with authenticated TLS only at
`mqtt.samskeyti.net:8883`, directly on `192.168.30.124`. There is no MQTT
Caddy route or plaintext listener. An exact AdGuard Home rewrite overrides
the general proxy wildcard; keep that rewrite synchronized to the DNS replicas.
A raw private IP is not a valid replacement for the certificate hostname.

The ignored `data/homeassistant/mqtt-tls/broker/` directory contains the
active broker configuration, certificate, key, password hashes, and ACL.
Keep it owned by `dante:dante`, with the key, hashes, and ACL restricted to
that account. The broker mounts this directory read-only and persists its
retained state in `data/mqtt/`. A fresh deployment needs these runtime files;
Compose alone must not invent replacement credentials.

`mqtt/acl` confines each JetKVM to its own telemetry and sensor discovery.
Home Assistant can read those topics and publish its own availability, but
cannot publish device commands. Keep JetKVM MQTT actions and keyboard macros
disabled, TLS enabled, and insecure certificate validation disabled. The live
Homelab dashboard uses real MQTT entities in Hardware Health at
`/homelab-overview/hardware`; keep the three status-only cards in that existing
view, not a separate KVM dashboard or view. Its YAML and the HA MQTT credential
remain only in the ignored runtime tree.

The certificate has an automated daily expiry check on Cerulean:
`jetkvm-mqtt-certificate.timer` invokes the root-owned installed copies of
`certificate.py`, `dns.py`, and `renew.py` in `/usr/local/lib/jetkvm-mqtt/`.
The corresponding service and timer sources are in `mqtt/`. Deploy reviewed
source changes to those root-owned copies as well; do not make a privileged
host service execute a guest's writable checkout directly.

Renewal begins below 30 days remaining. It uses the ACME libraries already
installed in Home Assistant, operating as `dante:dante`, and obtains a
separate Let's Encrypt certificate for the broker. DNS-01 changes run through
Cerulean's existing `pct exec 203` path, keeping the existing Cloudflare token
inside that guest. It creates and then removes only the broker's challenge
TXT record. Neither the existing Caddy certificate/key nor Caddy's service or
configuration is changed. Successful renewal atomically replaces the public
chain and sends SIGHUP only to `mqtt`. HA is not restarted. Both LXCs 124 and
203 must be running for issuance/renewal.

JetKVM 0.5.12 uses a bundled public-CA pool for MQTT and has no custom-CA input.
Its MQTT Video Signal reports the hardware capture state, not the combined
OS Services guest-video state. In particular, Oveður may show Video Signal
Off while OS Services guest video is available; do not invent an Online or
video sensor to conceal that distinction.
