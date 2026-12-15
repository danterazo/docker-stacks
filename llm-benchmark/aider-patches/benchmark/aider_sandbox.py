"""Fail-closed, offline Docker execution for Python benchmark code."""

import json
import os
from pathlib import Path
import selectors
import stat
import subprocess
import tempfile
import time
import uuid

ROOT = Path('/docker/llm-benchmark')
IMAGE = 'llm-benchmark-aider-sandbox:python312'
IMAGE_ID = None
IMAGE_ID_FILE = Path('/var/lib/llm-benchmark/aider-sandbox-image.json')
TEMP_ROOT = Path('/tmp/ai/llm-benchmark-aider-sandbox')
ENV = {'PATH': '/usr/bin:/bin', 'HOME': '/nonexistent'}
MAX_OUTPUT = 1024 * 1024
MAX_INPUT = 16 * 1024 * 1024
DRIVER = r'''
import os, shutil, sys
sys.path.insert(0, '/sandbox/site-packages')
shutil.copytree('/input', '/work/exercise')
os.chdir('/work/exercise')
kind, *names = sys.argv[1:]
if kind == 'test':
    import pytest
    sys.path.insert(0, os.getcwd())
    raise SystemExit(pytest.main(['-p', 'no:cacheprovider']))
if kind == 'lint':
    from flake8.main.cli import main
    sys.argv = ['flake8', '--select=E9,F821,F823,F831,F406,F407,F701,F702,F704,F706', '--show-source', '--isolated'] + names
    raise SystemExit(main())
raise SystemExit(4)
'''


class SandboxError(RuntimeError):
    """An isolation or test infrastructure failure, not a model failure."""


def docker(*args, timeout=30):
    try:
        return subprocess.run(['/usr/bin/docker', *args], env=ENV, capture_output=True,
                              text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SandboxError('Docker control operation failed') from exc


def stage_files(testdir, names, destination):
    total = 0
    for name in sorted(set(names)):
        rel = Path(name)
        if rel.is_absolute() or not rel.parts or any(p in ('.', '..') for p in rel.parts):
            raise SandboxError('invalid exercise file path')
        path = testdir
        for component in rel.parts:
            path = path / component
            try:
                mode = path.lstat().st_mode
            except OSError as exc:
                raise SandboxError('exercise input is missing') from exc
            if stat.S_ISLNK(mode):
                raise SandboxError('symlink in exercise input')
        if not stat.S_ISREG(mode):
            raise SandboxError('exercise input is not a regular file')
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                data = stream.read(MAX_INPUT + 1)
        except OSError as exc:
            raise SandboxError('cannot read exercise input') from exc
        total += len(data)
        if total > MAX_INPUT:
            raise SandboxError('exercise input exceeds limit')
        target = destination / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def expected_image_id():
    if IMAGE_ID is not None:
        expected = IMAGE_ID
    else:
        try:
            info = IMAGE_ID_FILE.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                raise SandboxError('sandbox image manifest is unsafe')
            manifest = json.loads(IMAGE_ID_FILE.read_text())
            if manifest.get('image') != IMAGE:
                raise SandboxError('sandbox image manifest does not match the configured image')
            expected = manifest.get('image_id')
        except SandboxError:
            raise
        except (OSError, ValueError, TypeError) as exc:
            raise SandboxError('sandbox image manifest is missing or invalid') from exc
    if (not isinstance(expected, str) or len(expected) != 71 or not expected.startswith('sha256:')
            or any(char not in '0123456789abcdef' for char in expected[7:])):
        raise SandboxError('sandbox image manifest has an invalid image ID')
    return expected


def ensure_image():
    expected = expected_image_id()
    image = docker('image', 'inspect', '--format', '{{.Id}}', IMAGE)
    if image.returncode != 0 or image.stdout.strip() != expected:
        raise SandboxError('approved sandbox image missing or changed; refusing execution')
    return expected


def ensure_temp_root():
    parent = TEMP_ROOT.parent
    try:
        parent_info = parent.lstat()
    except OSError as exc:
        raise SandboxError('task temp parent is missing') from exc
    if not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != os.geteuid():
        raise SandboxError('task temp parent is unsafe')
    try:
        TEMP_ROOT.mkdir(mode=0o700)
    except FileExistsError:
        pass
    except OSError as exc:
        raise SandboxError('cannot create task temp directory') from exc
    try:
        info = TEMP_ROOT.lstat()
    except OSError as exc:
        raise SandboxError('task temp directory is missing') from exc
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise SandboxError('task temp directory is unsafe')
    return TEMP_ROOT


def execute(testdir, files, kind, timeout=180, command_files=None):
    if kind not in ('test', 'lint') or not files:
        raise SandboxError('unsupported sandbox request')
    image_id = ensure_image()
    name = 'aider-sandbox-' + uuid.uuid4().hex
    command = None
    created = False
    try:
        with tempfile.TemporaryDirectory(prefix='input-', dir=ensure_temp_root()) as temp:
            stage_files(Path(testdir), files, Path(temp))
            args = ['create', '--name', name, '--network', 'none', '--read-only',
                    '--user', '1000:1000', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                    '--pids-limit', '64', '--memory', '512m', '--memory-swap', '512m', '--cpus', '1',
                    '--log-driver', 'none', '--tmpfs', '/tmp:rw,nosuid,nodev,noexec,size=32m,uid=1000,gid=1000,mode=700',
                    '--tmpfs', '/work:rw,nosuid,nodev,size=64m,uid=1000,gid=1000,mode=700',
                    '--mount', f'type=bind,src={temp},dst=/input,readonly',
                    '--env', 'HOME=/tmp', '--env', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD=1',
                    image_id, '-I', '-S', '-c', DRIVER, kind, *(command_files or files)]
            result = docker(*args)
            if result.returncode:
                raise SandboxError('sandbox container creation failed')
            created = True
            command = subprocess.Popen(['/usr/bin/docker', 'start', '--attach', name], env=ENV,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            selector = selectors.DefaultSelector()
            selector.register(command.stdout, selectors.EVENT_READ)
            output = bytearray()
            truncated = False
            deadline = time.monotonic() + timeout
            try:
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise SandboxError('sandbox execution timed out')
                    for key, _ in selector.select(min(remaining, 0.25)):
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        capacity = max(0, MAX_OUTPUT - len(output))
                        output.extend(chunk[:capacity])
                        truncated = truncated or len(chunk) > capacity
                command.wait(timeout=max(0.1, deadline - time.monotonic()))
            finally:
                selector.close()
            state = docker('inspect', '--format', '{{json .State}}', name)
            if state.returncode:
                raise SandboxError('cannot inspect sandbox exit status')
            try:
                state = json.loads(state.stdout)
                code = state['ExitCode']
            except (ValueError, KeyError, TypeError) as exc:
                raise SandboxError('invalid sandbox exit status') from exc
            if (state.get('Status') != 'exited' or state.get('OOMKilled') or state.get('Error')
                    or code not in (0, 1) or command.returncode != code):
                raise SandboxError('sandbox execution failed or was interrupted')
            text = output.decode('utf-8', errors='replace')
            if truncated:
                text += '\n[sandbox output truncated]\n'
            if code and not text.strip():
                text = 'Sandboxed command failed without output.\n'
            return code, text
    except SandboxError:
        raise
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        raise SandboxError('sandbox infrastructure failure') from exc
    finally:
        if command is not None:
            if command.poll() is None:
                command.kill()
                command.wait()
            if command.stdout is not None:
                command.stdout.close()
        cleanup = docker('rm', '--force', name)
        if created and cleanup.returncode:
            raise SandboxError('sandbox cleanup failed')
