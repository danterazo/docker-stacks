# LLM Benchmark Tools

CT 153 consolidates four benchmark families as pinned, non-autostarting Docker services:

| Tool | Pin |
| --- | --- |
| Aider | `5dc9490bb35f9729ef2c95d00a19ccd30c26339c` (`0.86.3.dev`) |
| Harbor | `0.28.0` |
| `lmms-eval` | `0.7.4`, CPU-only PyTorch |
| SWE-bench | `5.0.2` |

## Build

Build serially to avoid Kex resource spikes:

```bash
cd /docker/llm-benchmark
docker compose build aider
docker compose build harbor
docker compose build lmms-eval
docker compose build swebench
```

## Run

```bash
cd /docker/llm-benchmark
scripts/run aider --help
scripts/run harbor --help
scripts/run lmms-eval --help
scripts/run swebench --help
```

Each command is a one-shot profile service. Results bind-mount only `/var/lib/llm-benchmark/results` at `/results`. Containers receive no `/configs`, GPU, Docker socket, or secret mounts. Endpoint credentials must be supplied only for a concrete run and must not be written to this checkout.

## Runtime Credentials

Pass Hugging Face and OpenAI-compatible endpoint credentials through `HF_TOKEN` and `OPENAI_API_KEY`. Do not write token values into Compose files, lockfiles, command-line model arguments, logs, or Git.
