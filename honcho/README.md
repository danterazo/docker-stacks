# Honcho Pilot Stack

This stack is staged on `honcho` (LXC 129) in **Kex**. Honcho containers have
been pulled but are not started.

## Architecture

- Honcho API, Deriver, and MCP run in separate containers.
- PostgreSQL with pgvector is the vector store and system of record.
- Redis remains private to the Compose network for caching.
- The existing `llama-cuda` (151) endpoint performs tool-calling reasoning.
- A dedicated CPU llama.cpp container in this stack serves EmbeddingGemma
  300M. It avoids evicting the active 9B GPU model from `llama-cuda` (151).
- PostgreSQL and Redis use named Docker volumes in the LXC root filesystem.
  They are intentionally not bound to `/tank` because transactional databases
  do not belong on a general shared mount. PVE backs up the guest rootfs.
- The model library is bind-mounted read-only from
  `/tank/models/language/` through the LXC mount.

## Embedding Choice

Installed candidates include:

| Model | File Size | Intended Pilot Use |
| --- | ---: | --- |
| EmbeddingGemma 300M Q8 | 333.59 MB | Recommended first choice: small, local, and enough for short memory passages |
| Nomic Embed Text v2 MoE Q8 | 512.23 MB | Best installed alternative for multilingual retrieval |
| mxbai-embed-large-v1 F16 | 669.60 MB | Strong English-only alternative with a larger runtime footprint |
| BGE Large EN v1.5 F32 | 1.34 GB | Older English baseline; already installed as safetensors and GGUF |
| Qwen3 Embedding 8B Q8 | 8.05 GB | Highest-quality installed option, but a poor fit beside the active GPU chat model |
| Nomic Embed Code Q8 | 7.52 GB | Better for code search than conversational memory |

The current 16 GB GPU already uses about 10 GB effective VRAM for the active
Qwen 9B model and its context; Qwen3 Embedding 8B would create model eviction or
out-of-memory pressure. The pilot therefore uses EmbeddingGemma on Kex's 44
logical CPU threads inside the Honcho LXC. A separate embedding LXC is not
worth the extra lifecycle and network failure domain unless CPU throughput or
isolation becomes a measured problem.

Nomic Embed Text v2 MoE is the first comparison to benchmark if multilingual
quality is insufficient. Qwen3 Embedding 8B is the quality upgrade only after a
dedicated GPU-serving decision.

## Deferred Decisions

- Decide between LAN, Tailscale, or Caddy HTTPS exposure.
- Keep ports on loopback until authentication and firewall rules are approved.
- Enable Honcho authentication before any non-loopback publication.
- Add a PVE firewall rule for only the selected API/MCP source networks.
- Test tool calling, embeddings, derivation, and MCP end to end before importing
  history.
- Import a recent non-sensitive pilot workspace first, not all historical data.

## Validation Before First Start

```bash
docker compose config --quiet
docker compose pull
```

## First Start, After Design Approval

```bash
docker compose up -d
docker compose ps
```
