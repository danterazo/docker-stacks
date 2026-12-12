#!/usr/bin/env python3
"""Run TinyMediaManager's new-only native metadata workflow."""

import argparse
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import time
import http.client
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

TMM_CONTAINER = 'tinymediamanager'
TMM_NETWORK = 'plex-video-net'
TMM_DATA_ROOT = Path('/docker/plex-video/data/tinymediamanager')
SCRATCH_DIRECTORY = Path('/tmp/ai')
LOCK_PATH = SCRATCH_DIRECTORY / 'tmm-native-update.lock'
TMM_LOG_PATH = TMM_DATA_ROOT / 'logs' / 'tmm.log'
YELLOW = '\033[33m'
BLUE = '\033[34m'
ORANGE = '\033[38;2;255;158;100m'
RESET = '\033[0m'


class TmmMaintenanceError(RuntimeError):
    """Describe a TMM maintenance failure without exposing credentials."""


@dataclass(frozen=True)
class TmmConnection:
    base_url: str
    api_key: str
    connectors: Dict[str, str]


@dataclass
class TmmOutputSummary:
    datasources: int = 0
    new_movies: int = 0
    fresh_items: int = 0
    artwork_targets: int = 0


def format_human_line(
    label: str,
    message: str,
    use_color: bool,
    orange_text: Optional[str] = None,
) -> str:
    color = BLUE if label in {'NEW', 'FRESH', 'DOWNLOAD'} else YELLOW
    rendered = f'[{label}] {message}'
    if not use_color:
        return rendered
    if orange_text is None:
        return f'{color}{rendered}{RESET}'
    prefix, separator, suffix = rendered.rpartition(orange_text)
    if not separator:
        return f'{color}{rendered}{RESET}'
    return (
        f'{color}{prefix}{ORANGE}{orange_text}'
        f'{color}{suffix}{RESET}'
    )


def display_tmm_entity(entity: str) -> str:
    labels = {
        'movies': 'Movies',
        'TV shows': 'TV Shows',
    }
    return labels.get(entity, entity.title())


def parse_tmm_log_event(line: str) -> Optional[Dict[str, Any]]:
    match = re.search(
        r'Starting "update data sources" on datasource: '
        r'(?P<path>/media/videos/\S+)',
        line,
    )
    if match:
        return {'kind': 'scan', 'path': match.group('path')}

    match = re.search(r'New movies found: (?P<count>\d+)', line)
    if match:
        return {'kind': 'new_movies', 'count': int(match.group('count'))}

    match = re.search(
        r" - Scraping (?P<item>.+?) with '(?P<provider>[^']+)'",
        line,
    )
    if match:
        return {
            'kind': 'fresh',
            'item': match.group('item').strip(),
            'provider': match.group('provider'),
        }

    match = re.search(
        r"Getting missing artwork for '(?P<count>\d+)' "
        r'(?P<entity>movies|TV shows)',
        line,
    )
    if match:
        return {
            'kind': 'artwork',
            'count': int(match.group('count')),
            'entity': match.group('entity'),
        }

    match = re.search(
        r'Finished updating data sources :\) - took '
        r'(?P<duration>[0-9:. ]+ms)',
        line,
    )
    if match:
        return {
            'kind': 'scan_complete',
            'duration': match.group('duration').strip(),
        }
    return None


class TmmHumanReporter:
    def __init__(
        self,
        entity: str,
        operation: str,
        target_path: Optional[str],
    ) -> None:
        self.entity = entity
        self.operation = operation
        self.target_path = target_path
        self.summary = TmmOutputSummary()
        self.current_datasource: Optional[str] = None
        self.use_color = sys.stdout.isatty()
        try:
            self.offset = TMM_LOG_PATH.stat().st_size
            self.log_available = True
        except OSError as error:
            self.offset = 0
            self.log_available = False
            self.print_line('UPDATE', f'TMM detail log unavailable: {error}')

    def print_line(self, label: str, message: str) -> None:
        print(
            format_human_line(
                label=label,
                message=message,
                use_color=self.use_color,
            ),
            flush=True,
        )

    def drain_log(self) -> None:
        if not self.log_available:
            return
        try:
            current_size = TMM_LOG_PATH.stat().st_size
            if current_size < self.offset:
                self.offset = 0
            with TMM_LOG_PATH.open(
                mode='r',
                encoding='utf-8',
                errors='replace',
            ) as log:
                log.seek(self.offset)
                lines = log.readlines()
                self.offset = log.tell()
        except OSError as error:
            self.log_available = False
            self.print_line(
                'UPDATE',
                f'TMM detail log became unavailable: {error}',
            )
            return
        for line in lines:
            self.process_line(line=line)

    def process_line(self, line: str) -> None:
        event = parse_tmm_log_event(line=line)
        if not event:
            return
        kind = event['kind']
        if kind == 'scan':
            self.current_datasource = event['path']
            self.summary.datasources += 1
            self.print_line('UPDATE', f'scanning {event["path"]}')
        elif kind == 'new_movies' and event['count'] > 0:
            self.summary.new_movies += event['count']
            location = self.current_datasource or 'movie datasources'
            self.print_line(
                'NEW',
                f'{event["count"]} movie(s) in {location}',
            )
        elif kind == 'fresh':
            self.summary.fresh_items += 1
            self.print_line(
                'FRESH',
                f'{event["item"]} via {event["provider"]}',
            )
        elif kind == 'artwork':
            self.summary.artwork_targets += event['count']
            entity = display_tmm_entity(entity=event['entity'])
            if event['count']:
                message = (
                    f'artwork requested for {event["count"]} {entity}'
                )
            else:
                message = f'no missing artwork for {entity}'
            print(
                format_human_line(
                    label='DOWNLOAD',
                    message=message,
                    use_color=self.use_color,
                    orange_text=entity,
                ),
                flush=True,
            )
        elif kind == 'scan_complete':
            self.print_line(
                'UPDATE',
                f'datasource scan took {event["duration"]}',
            )

    def finish(self, duration_seconds: float) -> None:
        scope = self.target_path or 'all new items'
        self.print_line(
            'UPDATE',
            (
                f'{self.entity} {self.operation} completed for {scope}; '
                f'{self.summary.datasources} datasource(s), '
                f'{self.summary.new_movies} new movie(s), '
                f'{self.summary.fresh_items} metadata item(s), '
                f'{self.summary.artwork_targets} artwork target(s), '
                f'{duration_seconds:.1f}s'
            ),
        )
        self.print_line(
            'UPDATE',
            'TMM completed writeNFO for its selected scope; '
            'TMM does not report per-file NFO names',
        )


def run_json(command: List[str]) -> Dict[str, Any]:
    result = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or 'no output'
        raise TmmMaintenanceError(
            f'command failed with exit code {result.returncode}: {detail}'
        )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise TmmMaintenanceError('command did not return valid JSON') from error
    if not isinstance(payload, (dict, list)):
        raise TmmMaintenanceError('command returned an unexpected JSON value')
    return payload


def load_object(path: Path) -> Dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as error:
        raise TmmMaintenanceError(f'could not read JSON config: {path}') from error
    if not isinstance(payload, dict):
        raise TmmMaintenanceError(f'JSON config is not an object: {path}')
    return payload


def validate_no_thumb_artwork(
    movies: Dict[str, Any],
    tv_shows: Dict[str, Any],
) -> None:
    forbidden_scraper_types = {'THUMB', 'EXTRATHUMB'}
    checks = {
        'movie scraper metadata': set(movies.get('scraperMetadataConfig', []))
        & forbidden_scraper_types,
        'movie artwork display': set(movies.get('showArtworkTypes', []))
        & forbidden_scraper_types,
        'movie thumb filenames': movies.get('thumbFilenames', []),
        'movie set thumb filenames': movies.get('movieSetThumbFilenames', []),
        'movie extra thumbs': movies.get('imageExtraThumbs', False),
        'TV episode scraper metadata': set(
            tv_shows.get('episodeScraperMetadataConfig', [])
        )
        & {'THUMB'},
        'TV show scraper metadata': set(
            tv_shows.get('tvShowScraperMetadataConfig', [])
        )
        & {'THUMB', 'SEASON_THUMB'},
        'TV episode artwork display': set(
            tv_shows.get('showEpisodeArtworkTypes', [])
        )
        & {'THUMB'},
        'TV season artwork display': set(
            tv_shows.get('showSeasonArtworkTypes', [])
        )
        & {'SEASON_THUMB'},
        'TV episode thumb filenames': tv_shows.get(
            'episodeThumbFilenames', []
        ),
        'TV season thumb filenames': tv_shows.get(
            'seasonThumbFilenames', []
        ),
        'TV show thumb filenames': tv_shows.get('thumbFilenames', []),
    }
    enabled = [name for name, value in checks.items() if value]
    if enabled:
        raise TmmMaintenanceError(
            'TMM thumbnail artwork is enabled: ' + ', '.join(enabled)
        )


def inspect_tmm() -> TmmConnection:
    inspected = run_json(['docker', 'inspect', TMM_CONTAINER])
    if not isinstance(inspected, list) or len(inspected) != 1:
        raise TmmMaintenanceError('docker inspect returned an unexpected shape')
    container = inspected[0]
    if not isinstance(container, dict):
        raise TmmMaintenanceError('docker inspect returned an unexpected object')

    network_settings = container.get('NetworkSettings')
    networks = (
        network_settings.get('Networks')
        if isinstance(network_settings, dict)
        else None
    )
    mounts = container.get('Mounts')
    state = container.get('State')
    if not isinstance(state, dict) or not state.get('Running'):
        raise TmmMaintenanceError(f'{TMM_CONTAINER} is not running')
    if not isinstance(networks, dict) or TMM_NETWORK not in networks:
        raise TmmMaintenanceError(f'{TMM_CONTAINER} is not attached to {TMM_NETWORK}')
    address = networks[TMM_NETWORK].get('IPAddress')
    if not address:
        raise TmmMaintenanceError(f'{TMM_NETWORK} has no container IP address')

    data_mount = next(
        (
            mount
            for mount in mounts
            if isinstance(mount, dict) and mount.get('Destination') == '/data'
        ),
        None,
    ) if isinstance(mounts, list) else None
    if data_mount is None:
        raise TmmMaintenanceError('TMM /data mount was not found')
    mounted_root = Path(data_mount.get('Source') or '')
    if mounted_root != TMM_DATA_ROOT:
        raise TmmMaintenanceError(
            f'unexpected TMM data mount: {mounted_root}'
        )

    settings = load_object(mounted_root / 'data' / 'tmm.json')
    movies = load_object(mounted_root / 'data' / 'movies.json')
    tv_shows = load_object(mounted_root / 'data' / 'tvShows.json')
    validate_no_thumb_artwork(movies=movies, tv_shows=tv_shows)
    api_key = settings.get('httpApiKey') or settings.get('apiKey')
    if not api_key or not isinstance(api_key, str):
        raise TmmMaintenanceError('TMM HTTP API key is unavailable')
    connectors = {
        'movie': str(movies.get('movieConnector') or ''),
        'tvshow': str(tv_shows.get('tvShowConnector') or ''),
    }
    for entity, connector in connectors.items():
        if connector != 'PLEX':
            raise TmmMaintenanceError(
                f'TMM {entity} connector is {connector or "unset"}, expected PLEX'
            )
    return TmmConnection(
        base_url=f'http://{address}:7878/api',
        api_key=api_key,
        connectors=connectors,
    )


def state_is_busy(state: Dict[str, Any]) -> bool:
    return any(
        (
            bool(state.get('busy')),
            bool(state.get('mainTaskRunning')),
            bool(state.get('queuedMainTasks')),
            bool(state.get('imageDownloadsRunning')),
            bool(state.get('poolRunning')),
            bool(state.get('runningTasks')),
        )
    )


class TmmClient:
    def __init__(self, connection: TmmConnection) -> None:
        self.connection = connection

    def request(
        self,
        endpoint: str,
        payload: Optional[Any] = None,
    ) -> Dict[str, Any]:
        data = None
        headers = {
            'api-key': self.connection.api_key,
            'Accept': 'application/json',
        }
        if payload is not None:
            data = json.dumps(payload).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        request = urllib.request.Request(
            url=f'{self.connection.base_url}/{endpoint}',
            data=data,
            headers=headers,
            method='POST' if payload is not None else 'GET',
        )
        attempts = 3
        for attempt in range(1, attempts + 1):
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    raw = response.read()
                break
            except urllib.error.HTTPError as error:
                detail = error.read().decode('utf-8', errors='replace').strip()
                raise TmmMaintenanceError(
                    f'TMM {endpoint} returned HTTP {error.code}: {detail}'
                ) from error
            except (
                http.client.RemoteDisconnected,
                ConnectionResetError,
                TimeoutError,
                urllib.error.URLError,
            ) as error:
                if attempt == attempts:
                    raise TmmMaintenanceError(
                        f'TMM {endpoint} transient request failure after '
                        f'{attempts} attempts: {type(error).__name__}'
                    ) from error
                print(
                    f'[TMM] {endpoint} transient connection failure '
                    f'({type(error).__name__}); retrying {attempt + 1}/{attempts}',
                    file=sys.stderr,
                    flush=True,
                )
                time.sleep(5)
        try:
            result = json.loads(raw)
        except json.JSONDecodeError as error:
            raise TmmMaintenanceError(
                f'TMM {endpoint} returned invalid JSON'
            ) from error
        if not isinstance(result, dict):
            raise TmmMaintenanceError(f'TMM {endpoint} returned an object error')
        return result

    def state(self) -> Dict[str, Any]:
        response = self.request(endpoint='system')
        state = response.get('data')
        if not isinstance(state, dict):
            raise TmmMaintenanceError('TMM system response omitted data')
        return state

    def submit(self, endpoint: str, commands: List[Dict[str, Any]]) -> None:
        response = self.request(endpoint=endpoint, payload=commands)
        if response.get('message') != 'commands prepared':
            raise TmmMaintenanceError(
                f'TMM did not prepare {endpoint} commands: {response.get("message")}'
            )

    def wait_idle(
        self,
        timeout_minutes: int,
        on_poll: Optional[Callable[[], None]] = None,
    ) -> Dict[str, Any]:
        deadline = time.monotonic() + timeout_minutes * 60
        observed_work = False
        idle_polls = 0
        while time.monotonic() < deadline:
            if on_poll is not None:
                on_poll()
            state = self.state()
            busy = state_is_busy(state=state)
            if busy:
                observed_work = True
                idle_polls = 0
            else:
                idle_polls += 1
                if idle_polls >= 3 and observed_work:
                    return state
                if idle_polls >= 3 and not state.get('queuedMainTasks'):
                    return state
            time.sleep(5)
        raise TmmMaintenanceError(
            f'TMM did not become idle within {timeout_minutes} minutes'
        )


def build_commands(
    entity: str,
    operation: str = 'sync',
    target_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    if entity not in {'movie', 'tvshow'}:
        raise TmmMaintenanceError(f'unsupported TMM entity: {entity}')
    if operation == 'sync' and target_path is None:
        scope = {'name': 'new'}
        commands = [
            {'action': 'update'},
            {'action': 'scrape', 'scope': scope},
            {'action': 'downloadMissingArtwork', 'scope': scope},
        ]
        if entity == 'tvshow':
            commands.append(
                {
                    'action': 'downloadTheme',
                    'scope': scope,
                    'args': {'onlyMissing': True},
                }
            )
        commands.append({'action': 'writeNfo', 'scope': scope})
        return commands
    if not target_path:
        raise TmmMaintenanceError(f'{operation} requires a target path')
    scope = {'name': 'path', 'args': [target_path]}
    if operation == 'update':
        commands = [
            {'action': 'update', 'scope': scope},
            {'action': 'scrape', 'scope': scope},
            {'action': 'reloadMediaInfo', 'scope': scope},
            {'action': 'downloadMissingArtwork', 'scope': scope},
        ]
        if entity == 'tvshow':
            commands.append(
                {
                    'action': 'downloadTheme',
                    'scope': scope,
                    'args': {'onlyMissing': True},
                }
            )
        commands.append({'action': 'writeNfo', 'scope': scope})
        return commands
    if operation == 'nfo':
        return [
            {'action': 'reloadMediaInfo', 'scope': scope},
            {'action': 'downloadMissingArtwork', 'scope': scope},
            {'action': 'writeNfo', 'scope': scope},
        ]
    raise TmmMaintenanceError(f'unsupported TMM operation: {operation}')


def acquire_lock() -> Any:
    if SCRATCH_DIRECTORY.exists():
        info = SCRATCH_DIRECTORY.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise TmmMaintenanceError(f'{SCRATCH_DIRECTORY} is not a directory')
        if info.st_uid != os.getuid():
            raise TmmMaintenanceError(
                f'{SCRATCH_DIRECTORY} has unexpected ownership'
            )
    else:
        SCRATCH_DIRECTORY.mkdir(mode=0o2770)
        SCRATCH_DIRECTORY.chmod(0o2770)
    handle = LOCK_PATH.open(mode='a+', encoding='utf-8')
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        handle.close()
        raise TmmMaintenanceError('another TMM maintenance run is active') from error
    return handle


def selected_entities(value: str) -> List[str]:
    if value == 'all':
        return ['movie', 'tvshow']
    return [value]


def entity_for_path(path: str) -> str:
    parts = Path(path).relative_to('/media/videos').parts
    if not parts:
        raise TmmMaintenanceError('video path must include a library root')
    if parts[0] in {'anime', 'sports', 'tv-shows'}:
        return 'tvshow'
    if parts[0] in {'anime-movies', 'documentaries', 'movies'}:
        return 'movie'
    raise TmmMaintenanceError(f'unknown video library root: {parts[0]}')


def normalize_target_path(path: Optional[str]) -> Optional[str]:
    if path is None:
        return None
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = Path('/media/videos') / candidate
    normalized = Path(os.path.normpath(str(candidate)))
    try:
        normalized.relative_to('/media/videos')
    except ValueError as error:
        raise TmmMaintenanceError(
            'target path must be inside /media/videos'
        ) from error
    if normalized == Path('/media/videos'):
        raise TmmMaintenanceError('target path must select a movie or show')
    return str(normalized)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        '--mode',
        choices=('apply', 'dry-run'),
        default='apply',
        help='apply the native workflow or print the approved command plan',
    )
    parser.add_argument(
        '--operation',
        choices=('sync', 'update', 'nfo'),
        default='sync',
        help='native new-only sync or targeted path operation',
    )
    parser.add_argument(
        '--path',
        help='absolute /media/videos path or relative path below it',
    )
    parser.add_argument(
        '--entity',
        choices=('all', 'movie', 'tvshow'),
        default='all',
        help='TMM entity group to process',
    )
    parser.add_argument(
        '--timeout-minutes',
        type=int,
        default=720,
        help='maximum wait per entity workflow',
    )
    parser.add_argument(
        '--skip-busy',
        action='store_true',
        help='return success without submitting when TMM is busy',
    )
    parser.add_argument(
        '--output',
        choices=('json', 'human'),
        default='json',
        help='emit machine-readable events or live human-readable progress',
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        connection = inspect_tmm()
        client = TmmClient(connection=connection)
        state = client.state()
        if state_is_busy(state=state):
            if args.skip_busy:
                print(
                    json.dumps(
                        {
                            'event': 'skipped',
                            'reason': 'TMM busy',
                            'state': state,
                        },
                        sort_keys=True,
                    )
                )
                return 0
            raise TmmMaintenanceError('TMM is busy before maintenance started')
        target_path = normalize_target_path(path=args.path)
        if args.operation == 'sync' and target_path is not None:
            raise TmmMaintenanceError('sync does not accept --path')
        entities = (
            [entity_for_path(path=target_path)]
            if target_path is not None
            else selected_entities(value=args.entity)
        )
        if args.mode == 'dry-run':
            print(
                json.dumps(
                    {
                        'mode': 'dry-run',
                        'connectors': connection.connectors,
                        'state': state,
                        'operation': args.operation,
                        'path': target_path,
                        'entities': {
                            entity: build_commands(
                                entity=entity,
                                operation=args.operation,
                                target_path=target_path,
                            )
                            for entity in entities
                        },
                    },
                    sort_keys=True,
                )
            )
            return 0

        lock = acquire_lock()
        try:
            started = time.time()
            if args.output == 'json':
                print(
                    json.dumps(
                        {
                            'event': 'started',
                            'epoch': started,
                            'entities': entities,
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )
            else:
                print(
                    f'TMM {args.operation} starting for '
                    f'{", ".join(entities)}',
                    flush=True,
                )
            for entity in entities:
                commands = build_commands(
                    entity=entity,
                    operation=args.operation,
                    target_path=target_path,
                )
                reporter = None
                if args.output == 'json':
                    print(
                        json.dumps(
                            {
                                'event': 'submitting',
                                'entity': entity,
                                'commands': commands,
                            },
                            sort_keys=True,
                        ),
                        flush=True,
                    )
                else:
                    reporter = TmmHumanReporter(
                        entity=entity,
                        operation=args.operation,
                        target_path=target_path,
                    )
                    reporter.print_line(
                        'UPDATE',
                        f'submitting {entity} workflow',
                    )
                entity_started = time.monotonic()
                client.submit(endpoint=entity, commands=commands)
                final_state = client.wait_idle(
                    timeout_minutes=args.timeout_minutes,
                    on_poll=(
                        reporter.drain_log
                        if reporter is not None
                        else None
                    ),
                )
                if reporter is not None:
                    reporter.drain_log()
                    reporter.finish(
                        duration_seconds=time.monotonic() - entity_started
                    )
                else:
                    print(
                        json.dumps(
                            {
                                'event': 'completed',
                                'entity': entity,
                                'state': final_state,
                            },
                            sort_keys=True,
                        ),
                        flush=True,
                    )
            duration_seconds = time.time() - started
            if args.output == 'json':
                print(
                    json.dumps(
                        {
                            'event': 'finished',
                            'duration_seconds': round(duration_seconds, 3),
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )
            else:
                print(f'TMM finished in {duration_seconds:.1f}s', flush=True)
            return 0
        finally:
            lock.close()
    except TmmMaintenanceError as error:
        if args.output == 'human':
            print(f'TMM failed: {error}', file=sys.stderr)
        else:
            print(
                json.dumps({'event': 'failed', 'error': str(error)}),
                file=sys.stderr,
            )
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
