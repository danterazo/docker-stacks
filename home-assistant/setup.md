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
