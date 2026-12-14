#!/usr/bin/env python3
import argparse
import json
import time
import urllib.request


def request(url, model, prompt, max_tokens):
    body = json.dumps({
        'model': model,
        'messages': [{'role': 'user', 'content': prompt}],
        'max_tokens': max_tokens,
        'temperature': 0.2,
        'stream': True,
        'stream_options': {'include_usage': True},
    }).encode()
    req = urllib.request.Request(
        f'{url.rstrip("/")}/chat/completions',
        data=body,
        headers={'Content-Type': 'application/json'},
    )
    started = time.perf_counter()
    first_token_at = None
    content = []
    usage = {}
    with urllib.request.urlopen(req, timeout=600) as response:
        for raw in response:
            if not raw.startswith(b'data: '):
                continue
            payload = raw[6:].strip()
            if payload == b'[DONE]':
                break
            event = json.loads(payload)
            if event.get('usage'):
                usage = event['usage']
            choices = event.get('choices') or []
            delta = choices[0].get('delta', {}) if choices else {}
            piece = delta.get('content') or ''
            if piece and first_token_at is None:
                first_token_at = time.perf_counter()
            if piece:
                content.append(piece)
    finished = time.perf_counter()
    ttft_ms = (first_token_at - started) * 1000 if first_token_at else None
    duration_s = finished - (first_token_at or started)
    completion_tokens = usage.get('completion_tokens', 0)
    result = {
        'model': model,
        'wall_s': round(finished - started, 3),
        'ttft_ms': round(ttft_ms, 1) if ttft_ms is not None else None,
        'prompt_tokens': usage.get('prompt_tokens'),
        'completion_tokens': completion_tokens,
        'decode_tps': round(completion_tokens / duration_s, 2) if duration_s else None,
        'content': ''.join(content),
    }
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--prompt', required=True)
    parser.add_argument('--max-tokens', type=int, default=256)
    args = parser.parse_args()
    request(args.url, args.model, args.prompt, args.max_tokens)


if __name__ == '__main__':
    main()
