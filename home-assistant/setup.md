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

The `mqtt` service runs Mosquitto with authenticated TLS only on
`192.168.30.124:8883`. Clients use `mqtt.samskeyti.net:8883` through Caddy's
LAN Virtual IP, `192.168.40.203`. The exact AdGuard Home rewrite must agree
on every serving DNS replica. There is no plaintext listener.

Caddy's custom image includes `github.com/mholt/caddy-l4`. Its definition in
`caddy/configs/layer4/mqtt.conf` terminates TLS with the existing wildcard
certificate, then connects directly to `192.168.30.124:8883` using verified
TLS with server name `mqtt.samskeyti.net`. Never resolve the client-facing
hostname for this upstream, skip certificate validation, or copy Caddy's
private key to the broker. The broker still needs its own valid certificate.

The PVE firewall files for Caddy 203 and 204 allow TCP `8883` from the three
reserved JetKVM addresses (`192.168.50.42`, `192.168.50.43`, `192.168.50.10`)
and Home Assistant (`192.168.30.124`). A saved firewall file does not establish
that its rules are enforced: check the guest's `net0` firewall flag and active
PVE chains before claiming source restrictions. Enabling or disabling an
interface firewall is a separate network change, not part of adding a rule.
No router/WAN forwarding or Tailscale service publication is required.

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

The root-run `jetkvm-mqtt-certificate.timer`, corresponding service, and
installed `/usr/local/lib/jetkvm-mqtt/` helpers were removed from Cerulean
on 2026-12-16 at the user's request. **There is currently no automated renewal
for the broker certificate.** The current public certificate expires on
March 16, 2027 at 7:12pm CDT; a safe replacement or explicitly approved renewal
workflow must be completed before then.

Caddy continues managing its own frontend wildcard certificates, but it does
not currently manage or renew the separate broker certificate. Preserve
`data/homeassistant/mqtt-tls/broker/fullchain.pem` and `server.key` until a
verified replacement is active: Caddy 203/204 still require verified TLS
across the network to Mosquitto on HA 124. These are broker leaf-certificate
files, not system CA trust. Do not copy private keys or the Cloudflare
credential between guests, weaken TLS, or introduce shared certificate
storage without separate approval.

The historical service, timer, and issuance/renewal source files remain in
`mqtt/` as undeployed reference material. Their presence does not install or
schedule a job and does not authorize credential use; do not reinstall or run
them as part of routine Caddy or MQTT deployment.

JetKVM 0.5.12 uses a bundled public-CA pool for MQTT and has no custom-CA input.
Its MQTT Video Signal reports the hardware capture state, not the combined
OS Services guest-video state. In particular, Oveður may show Video Signal
Off while OS Services guest video is available; do not invent an Online or
video sensor to conceal that distinction.
