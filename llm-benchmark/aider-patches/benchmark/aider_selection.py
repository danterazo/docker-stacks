"""Stable benchmark case manifests; legacy runs are never changed."""

import hashlib
import json
from pathlib import Path

NAME = '.aider.selection.json'


class SelectionError(RuntimeError):
    pass


def fingerprint(directory):
    digest = hashlib.sha256()
    for path in sorted(directory.rglob('*')):
        if path.is_symlink():
            raise SelectionError('symlink in original exercise')
        if path.is_dir():
            continue
        if not path.is_file():
            raise SelectionError('non-file in original exercise')
        name = path.relative_to(directory).as_posix().encode()
        data = path.read_bytes()
        digest.update(len(name).to_bytes(8, 'big'))
        digest.update(name)
        digest.update(len(data).to_bytes(8, 'big'))
        digest.update(data)
    return digest.hexdigest()


def make_manifest(original, candidates, num_tests, options):
    paths = sorted(set(candidates), key=lambda name: hashlib.sha256(
        ('aider-subset-v1:' + name).encode()).digest())
    if num_tests > 0:
        paths = paths[:num_tests]
    if not paths:
        raise SelectionError('no exercises selected')
    hashes = {}
    for name in paths:
        rel = Path(name)
        if rel.is_absolute() or '..' in rel.parts:
            raise SelectionError('invalid exercise path')
        directory = original / rel
        if not directory.is_dir() or directory.is_symlink():
            raise SelectionError('original exercise is unavailable')
        hashes[name] = fingerprint(directory)
    return {'version': 1, 'cases': paths, 'source_sha256': hashes, 'options': options}


def validate_existing(dirname, manifest):
    file = dirname / NAME
    if not file.is_file():
        raise SelectionError('existing run has no selection manifest; start a new run')
    try:
        saved = json.loads(file.read_text())
    except (OSError, ValueError) as exc:
        raise SelectionError('invalid selection manifest') from exc
    if saved != manifest:
        raise SelectionError('selection, source files, or run options changed; start a new run')


def write_manifest(dirname, manifest):
    with (dirname / NAME).open('x') as stream:
        json.dump(manifest, stream, indent=2, sort_keys=True)
        stream.write('\n')


def validate_result(result, options, case_name=None):
    if not isinstance(result, dict) or 'exception' in result:
        raise SelectionError('invalid result')
    outcomes = result.get('tests_outcomes')
    if not isinstance(outcomes, list) or any(type(value) is not bool for value in outcomes):
        raise SelectionError('invalid test outcomes')
    if not options.get('no_unit_tests') and not outcomes:
        raise SelectionError('missing test outcomes')
    if any(outcomes[:-1]) or (options.get('tries') and len(outcomes) > options['tries']):
        raise SelectionError('inconsistent test outcomes')
    if result.get('num_error_outputs', 0) and not result.get('completion_tokens', 0):
        raise SelectionError('model returned no completion with errors')
    if case_name is not None and result.get('testcase') != case_name:
        raise SelectionError('result testcase does not match manifest')
    for key in ('model', 'edit_format', 'commit_hash'):
        if options.get(key) is not None and result.get(key) != options[key]:
            raise SelectionError(f'result {key} does not match manifest')
