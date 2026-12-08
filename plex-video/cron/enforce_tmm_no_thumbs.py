#!/usr/bin/env python3
"""Enforce TinyMediaManager's no-thumbnail artwork policy."""

import argparse
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

FORBIDDEN_ARTWORK = {
    'THUMB',
    'EXTRATHUMB',
    'SEASON_THUMB',
}


def remove_forbidden(values: Any) -> Any:
    if not isinstance(values, list):
        return values
    return [value for value in values if value not in FORBIDDEN_ARTWORK]


def enforce_policy(payload: Dict[str, Any], entity: str) -> List[str]:
    changes: List[str] = []
    list_fields = {
        'movies': (
            'scraperMetadataConfig',
            'showArtworkTypes',
            'thumbFilenames',
            'movieSetThumbFilenames',
        ),
        'tvshows': (
            'episodeScraperMetadataConfig',
            'tvShowScraperMetadataConfig',
            'showEpisodeArtworkTypes',
            'showSeasonArtworkTypes',
            'thumbFilenames',
            'episodeThumbFilenames',
            'seasonThumbFilenames',
            'seasonCheckArtwork',
            'episodeCheckArtwork',
        ),
    }[entity]
    for field in list_fields:
        if field not in payload:
            continue
        value = payload[field]
        if field.endswith('ThumbFilenames') or field == 'thumbFilenames':
            replacement: Any = []
        else:
            replacement = remove_forbidden(value)
        if value != replacement:
            payload[field] = replacement
            changes.append(field)
    if entity == 'movies' and payload.get('imageExtraThumbs') is not False:
        payload['imageExtraThumbs'] = False
        changes.append('imageExtraThumbs')
    return changes


def update_file(path: Path, entity: str, dry_run: bool) -> List[str]:
    payload = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(payload, dict):
        raise ValueError(f'JSON config is not an object: {path}')
    changes = enforce_policy(payload=payload, entity=entity)
    if changes and not dry_run:
        rendered = json.dumps(payload, indent=2, ensure_ascii=False) + '\n'
        descriptor, temporary_name = tempfile.mkstemp(
            dir=path.parent,
            prefix=f'.{path.name}.',
            text=True,
        )
        try:
            with os.fdopen(descriptor, mode='w', encoding='utf-8') as handle:
                handle.write(rendered)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary_name, path.stat().st_mode & 0o777)
            os.replace(temporary_name, path)
        except BaseException:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
            raise
    return changes


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-root', type=Path, default=Path('/data/data'))
    parser.add_argument('--dry-run', action='store_true')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    files: Tuple[Tuple[str, Path], ...] = (
        ('movies', args.data_root / 'movies.json'),
        ('tvshows', args.data_root / 'tvShows.json'),
    )
    for entity, path in files:
        changes = update_file(path=path, entity=entity, dry_run=args.dry_run)
        action = 'would correct' if args.dry_run else 'corrected'
        detail = ', '.join(changes) if changes else 'already compliant'
        print(f'{action} {path}: {detail}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
