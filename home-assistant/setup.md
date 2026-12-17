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

The single `mqtt` Mosquitto broker runs in Caddy LXC 203 on Cerulean, with
no network namespace and no published port. Clients use authenticated MQTT
at `mqtt.samskeyti.net:8883` through Caddy's LAN Virtual IP,
`192.168.40.203`. The exact AdGuard Home rewrite must agree on every serving
DNS replica.

Caddy's custom image includes `github.com/mholt/caddy-l4`. Caddy 203
terminates TLS with its managed wildcard certificate and connects to the
broker through the local Unix socket `unix//data/caddy/mqtt/socket/mqtt.sock`.
Caddy 204 and other relay replicas terminate client TLS, then connect to
`192.168.30.203:8883` using verified TLS with server name
`mqtt.samskeyti.net`. Every cross-guest hop is encrypted; the socket is
same-guest IPC, not a network plaintext listener. Never resolve the public
hostname for the relay upstream, skip TLS verification, or share Caddy's key.

The tracked Caddy Compose service uses the `mqtt-broker` profile only on 203.
Set `MQTT_ROLE=local` in ignored `/docker/caddy/.env.mqtt.local` on 203;
other replicas use `MQTT_ROLE=relay`, also the default. On 203, enable the
profile explicitly when starting Mosquitto; do not start a second broker on
204 or 205. The broker uses UID/GID `1000:1000`, `network_mode: none`, and
restricted local mounts. `unless-stopped` provides Docker restart persistence.

This is a single broker: loss of 203 or its Caddy TLS listener interrupts MQTT
whether or not 204 holds the Virtual IP. Existing Keepalived health checks cover
HTTP ports, not MQTT or broker state; do not claim independent broker failover.

The PVE firewall files for Caddy 203 and 204 allow TCP `8883` from the three
reserved JetKVM addresses (`192.168.50.42`, `192.168.50.43`, `192.168.50.10`)
and Home Assistant (`192.168.30.124`). A saved firewall file does not establish
that its rules are enforced: check the guest's `net0` firewall flag and active
PVE chains before claiming source restrictions. Before enabling 203's interface
firewall, separately review and allow verified relay sources, including 204;
the four client-only rules do not allow replica-to-replica MQTT. Recheck 205
when its node returns. Enabling or disabling an interface firewall is a
separate network change. No router/WAN forwarding or Tailscale service
publication is required.

The active broker's ignored runtime paths in 203 are
`/docker/caddy/data/mqtt/config/` for password hashes and ACL,
`/docker/caddy/data/mqtt/data/` for retained/session data, and
`/docker/caddy/data/mqtt/socket/` for the Unix socket. Keep them restricted
to the verified `dante:dante` owner; the broker reads auth files read-only.
Compose alone must not invent replacement credentials. Legacy files under
HA 124's `data/homeassistant/mqtt-tls/` and `data/mqtt/` are not the live
broker state; preserve them unless cleanup is separately authorized.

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
on 2026-12-16 at the user's request. The old broker-only leaf certificate and
key on 124 were also removed after migration; no separate broker certificate
is needed on the Unix socket. Caddy continues its existing wildcard-certificate
management independently on each proxy. Do not copy its private keys or
Cloudflare credential between guests.

Historical service, timer, and issuance/renewal source files remain under
`home-assistant/mqtt/` as undeployed reference material. Their presence does
not schedule a job or authorize credential use; do not reinstall or run them
as part of routine Caddy or MQTT deployment.

JetKVM 0.5.12 uses a bundled public-CA pool for MQTT and has no custom-CA input.
Its MQTT Video Signal reports the hardware capture state, not the combined
OS Services guest-video state. In particular, Oveður may show Video Signal
Off while OS Services guest video is available; do not invent an Online or
video sensor to conceal that distinction.
