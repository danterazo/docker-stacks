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

## Coordinator Workflow

Either  or  starts the same
coordinator workflow below. Treat the phrases as aliases rather than starting
different benchmark scopes.

Either `Benchmark my GPUs for inference` or `Benchmark my LLMs` starts the same
coordinator workflow below. Treat the phrases as aliases rather than starting
different benchmark scopes.

The coordinator discovers live `/v1/models` state before launching work. A
vision endpoint is eligible only when a loaded model advertises `image` input.

```bash
cd /docker/llm-benchmark
export STRATA_TOKEN="$(ssh dante@ovedur-wsl2 cat /home/dante/.creds/strata)"
export HF_TOKEN="$(ssh kex cat /root/.cache/huggingface/token)"
scripts/bench-preflight config/benchmarks.json vision
scripts/bench-run-vision runs-$(date +%Y%m%d)-NAME 8
scripts/bench-verify runs-$(date +%Y%m%d)-NAME
```

`bench-run-vision` starts one serialized worker per compatible endpoint. It is
safe to monitor those endpoint workers concurrently, but never start two model
requests against one endpoint. A worker is progressing only when model-request
token counters or persisted sample/result files advance. Container/process
existence is setup evidence, not benchmark progress.

Model selection is per endpoint: compatible models already reported as loaded
are first, followed by optional `models` permutations from
`config/benchmarks.json`, then the endpoint's `default_model` when needed. A
host with no explicit list and no loaded candidate uses only its default. Models
on one host run serially; different hosts run concurrently. A model that is not
loaded and cannot be confirmed compatible remains blocked rather than being
silently switched or scored as zero.

Keep credentials in process environment only. Do not place token values in
model arguments, Compose, logs, scripts, or result JSON. The scripts redact token-shaped text from worker logs.
