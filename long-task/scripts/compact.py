#!/usr/bin/env python3
"""Preserve a role checkpoint, compact its Herdr or Rex TUI once, then request restoration."""
import argparse
import contextlib
from datetime import datetime, timezone
import fcntl
import functools
import hashlib
import json
import os
import re
import shlex
import shutil
from pathlib import Path
import subprocess
import sys
import time
import urllib.parse
import uuid


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def secure_dir(path):
    require(not path.is_symlink(), 'state directory must not be a symlink')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def state_root():
    base = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state')))
    parent = secure_dir(base / 'long-task')
    return secure_dir(parent / 'compactions').resolve()


def save(path, value):
    temporary = path.with_suffix('.tmp')
    with temporary.open('x', encoding='utf-8') as output:
        os.chmod(temporary, 0o600)
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.write('\n')
    temporary.replace(path)


def herdr(*args, raw=False):
    require(os.environ.get('HERDR_ENV') == '1', 'automatic compaction requires a Herdr-managed TUI')
    result = subprocess.run([os.environ.get('HERDR_BIN_PATH', 'herdr'), *args],
                            capture_output=True, text=True, timeout=15)
    # CLI output can contain conversation text; retain only the error class/code.
    if result.returncode:
        try:
            code = json.loads(result.stderr or result.stdout).get('error', {}).get('code', 'cli_failed')
        except (ValueError, AttributeError):
            code = 'cli_failed'
        raise RuntimeError('Herdr command failed: ' + str(code))
    return result.stdout if raw else json.loads(result.stdout)


def host():
    # Rex is a GUI terminal, so a Herdr pane may also inherit the outer REX_BLOCK; Herdr wins.
    if os.environ.get('HERDR_ENV') == '1':
        return 'herdr'
    require(bool(os.environ.get('REX_BLOCK')), 'automatic compaction requires a Herdr- or Rex-managed TUI')
    return 'rex'


def rex(*args, raw=False, stdin=None):
    directory = os.environ.get('REX_BIN_DIR')
    binary = str(Path(directory) / 'rex') if directory else shutil.which('rex') or str(
        Path.home() / 'Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex')
    result = subprocess.run([binary, '--autostart=false', *args], input=stdin,
                            capture_output=True, text=True, timeout=15)
    # Output can contain conversation text; keep only the exit code.
    require(result.returncode == 0, f'Rex command failed: exit {result.returncode}')
    return result.stdout if raw else json.loads(result.stdout)


@functools.cache
def rex_session(block):
    for item in rex('api', 'call', 'session.list').get('sessions', []):
        blocks = rex('api', 'call', '-s', item['session_id'], 'session.list_blocks').get('blocks', [])
        if any(b.get('block_id') == block for b in blocks):
            return item['session_id']
    raise RuntimeError('Rex block not found')


def rex_call(block, method):
    return rex('block', 'call', '-s', rex_session(block), '-b', block, method)


# Same mapping and session lookup as Nakama (forsakesoul/nakama, internal/runtime/rex): the lock key needs identical
# pane_id (block), terminal_id (pid:<block top-level process>) and session on both sides.
REX_APPS = {'claude-code': 'claude', 'codex': 'codex', 'pi': 'pi', 'antigravity': 'agy'}
REX_OPEN_SESSION = {
    'codex': re.compile(r'/sessions/\d{4}/\d{2}/\d{2}/rollout-[^/]*-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$'),
    'agy': re.compile(r'/antigravity-cli/brain/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:/|$)'),
}


def rex_agent_session(block, kind, pid):
    """Rex reports no agent session; resolve it from the reporting process and accept exactly one candidate."""
    if not pid:
        return None
    if kind == 'claude':
        base = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
        try:
            value = json.loads((base / 'sessions' / f'{pid}.json').read_text())
        except (OSError, ValueError):
            return None
        return value.get('sessionId') if value.get('pid') == pid else None
    if kind == 'pi':
        return rex_pi_session(rex_call(block, 'program_resume_records').get('records', []), pid)
    # Codex (started with --no-daemon) and agy keep their session files open.
    out = subprocess.run(['lsof', '-n', '-P', '-F', 'n', '-p', str(pid)], capture_output=True, text=True, timeout=15).stdout
    return rex_open_session(kind, [line[1:] for line in out.splitlines() if line.startswith('n')])


def rex_pi_session(records, pid):
    # Rex keeps one record per launch; `chosen` only predicts the next restart, so two sessions for this pid mean unknown.
    found = set()
    for record in records:
        command = record.get('command') or []
        if record.get('owner', {}).get('pid') == pid and record.get('program') == 'pi' and '--session' in command[:-1]:
            found.add(command[command.index('--session') + 1])
    return found.pop() if len(found) == 1 else None


def rex_open_session(kind, paths):
    found = {m[1] for path in paths if (m := REX_OPEN_SESSION[kind].search(path))}
    return found.pop() if len(found) == 1 else None


def rex_cwd(block, process):
    try:
        url = urllib.parse.urlparse(rex_call(block, 'pwd').get('pwd') or '')
        if url.scheme == 'file' and url.path:
            return urllib.parse.unquote(url.path)
    except (RuntimeError, ValueError):
        pass
    return (process.get('foreground') or {}).get('cwd') or (process.get('child') or {}).get('cwd')


def rex_terminal(process):
    pid = (process.get('child') or {}).get('pid')
    return f'pid:{pid}' if pid else None


def rex_agent(block):
    """Shape a Rex block like Herdr's `agent get` result."""
    records = [r for r in rex_call(block, 'program_status').get('records', []) if r.get('app')]
    # A blocked child record (startup/trust dialog) blocks the whole agent; otherwise use the root record.
    record = (next((r for r in records if r.get('state') == 'blocked'), None)
              or next((r for r in records if not r.get('id')), None) or (records[0] if records else {}))
    process = rex_call(block, 'process')
    kind = REX_APPS.get(record.get('app'))
    state = record.get('state')
    return {'name': '', 'pane_id': block, 'terminal_id': rex_terminal(process), 'agent': kind,
            'agent_status': (state if state in ('working', 'blocked', 'done', 'idle') else 'idle') if record else None,
            'cwd': rex_cwd(block, process),
            'agent_session': {'value': rex_agent_session(block, kind, record.get('owner', {}).get('pid')) if kind else None}}


REX_CSI = re.compile(r'\x1b\[([0-9;?]*)([@-~])')
REX_OSC = re.compile(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)')
REX_OTHER_ESC = re.compile(r'\x1b[()][0-9A-Za-z]|\x1b[=>78]')


def rex_visible(vt, rows):
    """Normalize a Rex VT capture to Herdr's per-row SGR text and keep the bottom screen."""
    vt = REX_OTHER_ESC.sub('', REX_OSC.sub('', vt.replace('\r\n', '\n').removesuffix('\n')))
    vt = REX_CSI.sub(lambda m: m[0] if m[2] == 'm' else ' ' * max(int(m[1]) if m[1].isdigit() else 1, 1)
                     if m[2] == 'C' else '', vt)
    return '\n'.join(vt.replace('\r', '').split('\n')[-rows:])


def caller_pane():
    if host() == 'rex':
        block = os.environ['REX_BLOCK']
        require(rex('whoami', '--json').get('block_id') == block, 'REX_BLOCK does not match rex whoami')
        return block
    pane = os.environ.get('HERDR_PANE_ID')
    require(pane, 'HERDR_PANE_ID is required; no focused-pane fallback')
    return pane


def pane_view(pane):
    """Return (terminal_id, scrolled to bottom, reader of the visible ANSI screen)."""
    if host() == 'rex':
        def read():
            rows = rex_call(pane, 'size')['rows']
            require(rows > 0, 'Rex block size is unavailable')
            return rex_visible(rex('capture', '-s', rex_session(pane), '-b', pane, '--format', 'vt', raw=True), rows)
        # Rex captures the bottom screen whatever the client viewport shows.
        return rex_terminal(rex_call(pane, 'process')), True, read
    view = herdr('pane', 'get', pane)['result']['pane']
    return (view.get('terminal_id'), view.get('scroll', {}).get('offset_from_bottom') == 0,
            lambda: herdr('pane', 'read', pane, '--source', 'visible', '--format', 'ansi', raw=True))


def prompt_pane(pane, text):
    if host() == 'herdr':
        herdr('agent', 'prompt', pane, text)
        return
    session = rex_session(pane)
    # A paste event keeps a multi-line prompt from being submitted line by line.
    event = {'session_id': session, 'block_id': pane, 'event': {'type': 'paste', 'payload': {'text': text}}}
    rex('api', 'call', '-s', session, 'block.event', '-', raw=True, stdin=json.dumps(event))
    time.sleep(0.3)  # let the TUI finish the paste so Enter is not folded into it
    rex('send-key', '-s', session, '-b', pane, 'enter', raw=True)


SGR = re.compile(r'\x1b\[[0-9;]*m')
# A dim Codex placeholder follows the prompt marker; typed text has normal intensity.
DIM_TEXT = re.compile(r'\x1b\[2m(?:\x1b\[(?:38|48);[0-9;]+m)*[^\x1b]*\x1b\[0m')
# Codex's default theme leaves padding unstyled; codex 0.174 draws a full-width rule above and below the prompt row.
DEFAULT_CODEX_PLACEHOLDER = re.compile(r'^\x1b\[0m\x1b\[1m›\x1b\[0m \x1b\[0m\x1b\[2m[^\x1b]+\x1b\[0m$')
BORDERED_CODEX_EMPTY = re.compile(r'^\x1b\[0m\x1b\[1m›(?: \x1b\[0m|\x1b\[0m \x1b\[0m)\x1b\[2m[^\x1b]+\x1b\[0m$')
AGY_PLACEHOLDER = re.compile(r'^\x1b\[0m\x1b\[38;2;66;133;244m>(?:\x1b\[0m \x1b\[0m| \x1b\[0m)\x1b\[38;2;95;99;104m[^\x1b]+\x1b\[0m$')


CLAUDE_NAMED_BORDER = re.compile(r'─{3,} \S.* ─')


def empty_composer(kind, screen):
    rows = screen.replace('\r\n', '\n').split('\n')
    plain = [SGR.sub('', row).rstrip('\r') for row in rows]
    if kind == 'codex':
        footer = lambda start: all(not r.strip() or r.startswith('  ') for r in plain[start:])
        for i in reversed(range(1, len(rows))):
            if plain[i].startswith('›'):
                if i + 1 < len(rows) and re.fullmatch('─{3,}', plain[i-1]) and re.fullmatch('─{3,}', plain[i+1]):
                    return BORDERED_CODEX_EMPTY.fullmatch(rows[i]) is not None and footer(i + 2)
                if i + 1 >= len(rows) or plain[i-1].strip() or plain[i+1].strip():
                    return False
                if DEFAULT_CODEX_PLACEHOLDER.fullmatch(rows[i]):
                    return footer(i + 2)
                return (footer(i + 2)
                        and '\x1b[1m' in rows[i] and DIM_TEXT.search(rows[i]) is not None
                        and '\x1b[48;' in rows[i+1]
                        and SGR.sub('', DIM_TEXT.sub('', rows[i])).strip() == '›')
        return False
    # Only the last bordered editor counts. A multi-row or clipped editor is uncertain.
    for i in reversed(range(2, len(rows))):
        if re.fullmatch('─{3,}', plain[i]):
            # A named Claude session draws its name into the top border: ──── <name> ─.
            if rows[i-2] != rows[i] and not (kind == 'claude' and CLAUDE_NAMED_BORDER.fullmatch(plain[i-2])):
                return False
            if kind == 'pi':
                return rows[i-1].startswith('\x1b[0m\x1b[7m ') and not plain[i-1].strip()
            if kind == 'agy':
                if i >= 3 and plain[i-3].lstrip().startswith('▸'):
                    return False
                below = [r for r in plain[i+1:] if r.strip()]
                if len(below) > 1 or any(r.lstrip().startswith('└ ') for r in below):
                    return False
                # agy 1.6 leaves trailing spaces on an empty prompt row (launch banner, after deleting a draft) and never draws blank drafts.
                return plain[i-1].rstrip(' ') == '>' or AGY_PLACEHOLDER.fullmatch(rows[i-1]) is not None
            return (rows[i-1] in ('❯\xa0', '❯\xa0\x1b[0m\x1b[7m \x1b[0m')
                    and all(not r.strip() or r.startswith('  ') for r in plain[i+1:]))
    return False


AGY_UUID = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')


def agent(pane):
    value = rex_agent(pane) if host() == 'rex' else herdr('agent', 'get', pane).get('result', {}).get('agent', {})
    session = value.get('agent_session') or {}
    identity = {key: value.get(key) for key in ['name', 'pane_id', 'terminal_id', 'agent']}
    identity['session'] = session.get('value')
    # A pane name is a display label (often unset); drift checks still compare it, but only the ids are required.
    require(all(v for k, v in identity.items() if k != 'name'), 'agent identity/session is incomplete')
    require(value.get('agent') in SUPPORTED_AGENTS, 'unsupported agent kind')
    require(value.get('agent_status') in ['working', 'idle', 'done'], 'agent is blocked, unknown or has no status')
    require(bool(value.get('cwd')), 'agent cwd is unavailable')
    return value, identity


def tail(path, start=None):
    with path.open('rb') as source:
        size = source.seek(0, 2)
        if start is None:
            offset = max(0, size - 2 * 1024 * 1024)
            source.seek(offset)
            if offset:
                source.readline()
        else:
            # Codex replacement_history can exceed the entire tail. Keep the request
            # boundary fixed so a large event cannot hide earlier cancellation either.
            require(size >= start, 'transcript truncated during compaction')
            source.seek(start)
        records = []
        for line in source:
            try:
                records.append(json.loads(line))
            except (ValueError, UnicodeDecodeError):
                continue
    return records


def record_time(record):
    try:
        raw = record.get('timestamp') or record.get('created_at') or ''
        return datetime.fromisoformat(raw.replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError):
        return 0


def text(content):
    if isinstance(content, str):
        return content
    return '\n'.join(item.get('text', '') for item in content or []
                     if isinstance(item, dict) and item.get('type') in ['text', 'input_text', 'output_text'])


def messages(record, kind):
    """Return only user text and final assistant text, never tool/thinking payloads."""
    if kind == 'codex':
        payload = record.get('payload', {})
        if record.get('type') == 'event_msg':
            if payload.get('type') == 'task_complete':
                return '', payload.get('last_agent_message') or ''
            if payload.get('type') == 'user_message':
                return payload.get('message') or '', ''
        if record.get('type') == 'response_item' and payload.get('type') == 'message':
            role = payload.get('role')
            content = text(payload.get('content'))
            return (content if role == 'user' else '',
                    content if role == 'assistant' and payload.get('channel') == 'final' else '')
    elif record.get('type') in ['message', 'user', 'assistant']:
        if record.get('isCompactSummary') is True:
            return '', ''
        message = record.get('message', {})
        role = message.get('role')
        content = text(message.get('content'))
        # A local slash command (/model, /compact ...) is handled by the TUI and starts no agent turn; Claude Code
        # records it as the command line plus a meta caveat and its stdout/stderr, none of which is user input.
        if kind == 'claude' and role == 'user' and (record.get('isMeta') is True or content.lstrip().startswith(
                ('<command-name>', '<local-command-stdout>', '<local-command-stderr>', '<local-command-caveat>'))):
            return '', ''
        final = role == 'assistant' and (kind != 'pi' or message.get('stopReason') == 'stop')
        return content if role == 'user' else '', content if final else ''
    elif kind == 'agy':
        if record.get('status') in ('ERROR', 'CANCELED', 'CANCELLED'):
            return '', ''
        rtype = record.get('type')
        if rtype == 'USER_INPUT':
            raw = record.get('content') or ''
            if '<USER_REQUEST>' in raw and '</USER_REQUEST>' in raw:
                body = raw.split('<USER_REQUEST>', 1)[1].split('</USER_REQUEST>', 1)[0].strip()
            else:
                body = raw.strip()
            if body == '/compact' or body.startswith('/compact '):
                return '', ''
            return body, ''
        if rtype == 'PLANNER_RESPONSE' and not record.get('tool_calls'):
            return '', record.get('content') or ''
    return '', ''


def compaction(record, kind):
    if kind == 'codex':
        valid = record.get('type') == 'compacted' and isinstance(record.get('payload'), dict)
    elif kind == 'pi':
        valid = (record.get('type') == 'compaction' and bool(record.get('summary'))
                 and bool(record.get('firstKeptEntryId')))
    elif kind == 'agy':
        valid = (record.get('type') == 'CHECKPOINT'
                 and record.get('status') not in ('ERROR', 'CANCELED', 'CANCELLED')
                 and isinstance(record.get('step_index'), int)
                 and bool(record.get('created_at')))
        return digest(json.dumps({'type': 'CHECKPOINT', 'step_index': record['step_index'],
                                  'created_at': record['created_at']}, sort_keys=True)) if valid else None
    else:
        valid = record.get('type') == 'system' and record.get('subtype') == 'compact_boundary'
    return digest(json.dumps(record, sort_keys=True)) if valid else None


def transcript(identity, override):
    session = identity['session']
    kind = identity['agent']
    roots = {'codex': '.codex/sessions', 'pi': '.pi/agent/sessions', 'claude': '.claude/projects'}
    if os.path.isabs(session):
        bound = Path(session).resolve(strict=True)
        require(not override or Path(override).resolve(strict=True) == bound,
                'transcript override differs from the active session path')
        candidates = [bound]
    elif override:
        candidates = [Path(override or session)]
    elif kind == 'agy':
        require(bool(AGY_UUID.fullmatch(session)), 'unsafe session id')
        candidate = Path.home() / '.gemini/antigravity-cli/brain' / session / '.system_generated/logs/transcript.jsonl'
        candidates = [candidate] if candidate.is_file() else []
    else:
        require(all(c.isalnum() or c in '-_' for c in session), 'unsafe session id')
        candidates = list((Path.home() / roots[kind]).rglob('*' + session + '.jsonl'))
    require(len(candidates) == 1, 'cannot resolve exactly one native session transcript; use --transcript')
    path = candidates[0].resolve(strict=True)
    with path.open(encoding='utf-8') as source:
        header = json.loads(source.readline(65536))
    if kind == 'codex':
        sid = header.get('payload', {}).get('id') or header.get('payload', {}).get('session_id')
        require(header.get('type') == 'session_meta' and bool(sid), 'invalid Codex session header')
    elif kind == 'pi':
        sid = header.get('id')
        require(header.get('type') == 'session' and bool(sid), 'invalid Pi session header')
    elif kind == 'agy':
        require(isinstance(header.get('step_index'), int)
                and header.get('type') in ('USER_INPUT', 'PLANNER_RESPONSE', 'SYSTEM_MESSAGE', 'CHECKPOINT', 'GENERIC'),
                'invalid agy transcript header')
        if path.parent.name == 'logs' and path.parent.parent.name == '.system_generated':
            sid = path.parent.parent.parent.name
        else:
            sid = header.get('conversation_id') or session
    else:
        ids = {r.get('sessionId') for r in [header, *tail(path)] if r.get('sessionId')}
        require(len(ids) == 1, 'Claude transcript must identify one session')
        sid = ids.pop()
    require(os.path.isabs(session) or sid == session, 'transcript does not match the active agent session')
    return str(path)


def git_snapshot(cwd):
    result = {}
    for key, args in [('head', ['rev-parse', 'HEAD']), ('branch', ['branch', '--show-current']),
                      ('status', ['status', '--porcelain=v1'])]:
        value = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True, timeout=15)
        result[key] = value.stdout.strip() if value.returncode == 0 else None
    return result


# Cross-process contract shared with Nakama (forsakesoul/nakama, cmd/nakama/compactgate.go):
# locks/<D>/ marks a compaction window; input/<D>.lock is an flock held by both sides so that
# "start compacting" and "submit a prompt" never interleave. D is the sha256 of
# json.dumps({pane_id, terminal_id, session}, sort_keys=True). `contract` prints
# {"input_lock": 1, "agents": [...], "hosts": [...]}. Change both repos together.
INPUT_LOCK_CONTRACT = 1
SUPPORTED_AGENTS = ['claude', 'codex', 'pi', 'agy']
SUPPORTED_HOSTS = ['herdr', 'rex']


def identity_digest(identity):
    return digest(json.dumps({key: identity[key] for key in ['pane_id', 'terminal_id', 'session']}, sort_keys=True))


@contextlib.contextmanager
def input_lock(root, identity, wait=10.0):
    path = secure_dir(root / 'input') / (identity_digest(identity) + '.lock')
    with open(path, 'a') as handle:  # never removed: the kernel releases the flock when the holder exits
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                require(time.monotonic() < deadline, 'input lock busy: a delivery to this session is in progress')
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def start(args):
    pane = caller_pane()
    current, identity = agent(pane)
    require(identity['pane_id'] == pane, 'caller pane identity changed')
    raw = Path(args.capsule).read_text(encoding='utf-8')
    require(len(raw.encode()) <= 65536, 'checkpoint exceeds 64 KiB')
    capsule = json.loads(raw)
    require(capsule.get('role') in ['owner', 'advisor', 'worker', 'standalone'], 'unknown role')
    require(capsule.get('resume_mode') in ['continue', 'wait', 'blocked'], 'unknown resume mode')
    for field in ['task_id', 'instance', 'context']:
        require(isinstance(capsule.get(field), str) and capsule[field].strip(), 'missing capsule field: ' + field)
    native = transcript(identity, args.transcript)
    root = state_root()
    locks = secure_dir(root / 'locks')
    lock = locks / identity_digest(identity)
    # Under the shared input lock: a delivery that already passed its last check finishes first,
    # and every later delivery sees this compaction lock.
    with input_lock(root, identity):
        try:
            lock.mkdir(mode=0o700)
        except FileExistsError:
            candidates = []
            for record in root.glob('*/request.json'):
                try:
                    if json.loads(record.read_text())['lock'] == str(lock):
                        state = json.loads(record.with_name('state.json').read_text())
                        if state['phase'] != 'restore_sent' and not state.get('lock_released'):
                            candidates.append(f"{record.with_name('state.json')} ({state['phase']}, {state.get('error', 'pending')})")
                except (OSError, ValueError, KeyError):
                    continue
            raise RuntimeError(f"existing compaction lock {lock}; matching requests: "
                               + (', '.join(candidates) or 'unknown')
                               + "; confirm the controller has exited and reconcile compaction and restoration in the native "
                               + f"transcript. Only then release the empty lock with: rmdir {shlex.quote(str(lock))}") from None
    request_id = str(uuid.uuid4())
    directory = secure_dir(root / request_id)
    try:
        save(directory / 'capsule.json', capsule)
        # Capture the append position before the request timestamp or any controller work.
        transcript_start = Path(native).stat().st_size if identity['agent'] == 'codex' else None
        tail_records = tail(Path(native))
        # The host may keep reporting its own directory after the session moves (e.g. into a git worktree):
        # 'cwd' detects a host change during compaction, 'work_cwd' is the repository being worked on.
        request = {'id': request_id, 'identity': identity, 'cwd': str(Path(current['cwd']).resolve()),
                   'work_cwd': str(Path.cwd().resolve()),
                   'transcript': native, 'transcript_start': transcript_start, 'capsule_sha256': digest(raw),
                   'created_at': time.time(), 'timeout': args.timeout,
                   'ready_marker': 'LONG_TASK_READY:' + request_id, 'lock': str(lock),
                   'git': git_snapshot(str(Path.cwd())),
                   'previous_step_index': max((r.get('step_index', -1) for r in tail_records
                                               if isinstance(r.get('step_index'), int)), default=-1),
                   'previous_compactions': list({compaction(r, identity['agent'])
                                                 for r in tail_records} - {None})}
        # Hash the actual serialized capsule; the input may use different whitespace.
        request['capsule_sha256'] = digest((directory / 'capsule.json').read_text())
        save(directory / 'request.json', request)
        save(directory / 'state.json', {'phase': 'waiting_ready'})
        with (directory / 'controller.log').open('x') as log:
            os.chmod(directory / 'controller.log', 0o600)
            process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), 'run',
                                        '--request', str(directory)], stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=log, start_new_session=True)
        print(json.dumps({'request': str(directory), 'ready_marker': request['ready_marker'],
                          'controller_pid': process.pid}, ensure_ascii=False))
    except Exception:
        lock.rmdir()
        raise


def run(args):
    directory = Path(args.request).resolve(strict=True)
    require(directory.parent == state_root(), 'request must be in private long-task state')
    request = json.loads((directory / 'request.json').read_text())
    require(directory.name == request['id'], 'request id/path mismatch')
    state_path = directory / 'state.json'
    state = json.loads(state_path.read_text())
    require(state['phase'] == 'waiting_ready', 'request already consumed; do not repeat compaction')
    (directory / 'controller.claim').mkdir(mode=0o700)
    started = time.monotonic()
    native = Path(request['transcript'])
    kind = request['identity']['agent']
    marker = request['ready_marker']
    previous_compactions = set(request['previous_compactions'])
    attempted = False

    def update(phase, **fields):
        state.update(phase=phase, **fields)
        save(state_path, state)

    def observe(timeout_error='deadline exceeded; inspect native state before retrying'):
        require(time.monotonic() - started < request['timeout'], timeout_error)
        require(digest((directory / 'capsule.json').read_text()) == request['capsule_sha256'], 'saved checkpoint changed')
        value, identity = agent(request['identity']['pane_id'])
        require(identity == request['identity'], 'agent identity changed; recovery was not sent')
        require(Path(value.get('cwd', '')).resolve() == Path(request['cwd']), 'agent cwd changed')
        require(value.get('agent_status') not in ['blocked', 'unknown'], 'agent is blocked or unknown')
        if kind == 'agy':
            prev_step = request.get('previous_step_index', -1)
            records = [r for r in tail(native) if isinstance(r.get('step_index'), int) and r['step_index'] > prev_step]
        else:
            records = [r for r in tail(native, request.get('transcript_start'))
                       if record_time(r) >= request['created_at']]
        for record in records:
            user, _ = messages(record, kind)
            require(not user.strip() or user.strip() == '/compact', 'new user input arrived; recovery requires reconciliation')
        # Some Herdr engines omit this optional flag; native completion evidence is still required below.
        input_ready = 'interactive_ready' not in value or value['interactive_ready'] is True
        ready = value.get('agent_status') in ['idle', 'done'] and input_ready
        observation = {'agent_status': value.get('agent_status'),
                       'interactive_ready': value.get('interactive_ready'),
                       'ready_marker_seen': any(messages(r, kind)[1].strip().endswith(marker) for r in records)}
        if state.get('observation') != observation:
            state['observation'] = observation
            save(state_path, state)
        return ready, records

    def fresh_compactions(records):
        return [event for record in records if (event := compaction(record, kind)) and event not in previous_compactions]

    def submit(prompt):
        nonlocal attempted
        pane = request['identity']['pane_id']
        timeout_error = 'input box occupied or unrecognized; finish editing and reconcile before retrying'
        while True:
            ready, records = observe(timeout_error)
            require(ready, 'agent became busy before submission')
            if prompt == '/compact' and fresh_compactions(records):
                return
            terminal, bottom, read = pane_view(pane)
            require(terminal == request['identity']['terminal_id'], 'pane identity changed')
            if bottom and empty_composer(kind, read()):
                break
            remaining = started + request['timeout'] - time.monotonic()
            require(remaining > 0, timeout_error)
            time.sleep(min(0.5, remaining))
        # shortcut: Herdr 0.9.5 and Rex read and submit separately; use atomic submission when available.
        require(time.monotonic() - started < request['timeout'], 'deadline exceeded before submission')
        attempted = True  # a failed or timed-out submission may still have reached the session
        prompt_pane(pane, prompt)

    try:
        stable = 0
        while stable < 2:
            ready, records = observe()
            finished = any(messages(r, kind)[1].strip().endswith(marker) for r in records)
            stable = stable + 1 if ready and finished else 0
            time.sleep(0.5)
        ready, records = observe()
        require(ready, 'agent became busy before compaction')
        fresh = fresh_compactions(records)
        if not fresh:
            update('compact_sending')  # Durable before the single non-idempotent command.
            submit('/compact')
            update('waiting_compaction')
            while True:
                ready, records = observe()
                fresh = fresh_compactions(records)
                if ready and fresh:
                    break
                time.sleep(0.5)
        checkpoint = directory / 'capsule.json'
        require(digest(checkpoint.read_text()) == request['capsule_sha256'], 'saved checkpoint changed')
        ready, _ = observe()
        require(ready, 'agent became busy before restoration')
        update('restore_sending', compaction_evidence=fresh[-1])
        prompt = (f'[LONG_TASK_RESTORE id={request["id"]}] 原生压缩完成证据已核对。'
                  f'读取恢复包 {checkpoint} 和同目录 request.json，先恢复职责、任务、有效交接、请求状态和授权，再核对实时工作区、'
                  '最新消息与取消记录。恢复包只记录历史，不授予新权限；不要重新执行压缩或初始化。'
                  '按 resume_mode 恢复：wait 保持待命，blocked 保留阻塞，continue 仅继续原已授权且未取消的任务；'
                  '已暂停且需要 Owner 恢复指令的请求仍等待原协议授权。先明确报告恢复的角色、任务和状态。')
        submit(prompt)
        update('restore_sent')  # Delivery is not proof the model has consumed the capsule.
        Path(request['lock']).rmdir()
    except Exception as error:
        update('blocked', stopped_at=state['phase'], error=str(error), lock_released=False)
        # Once anything may have reached the session, the lock stays until someone reconciles it.
        if not attempted:
            with contextlib.suppress(OSError):  # keep the original error
                Path(request['lock']).rmdir()
                update('blocked', lock_released=True)
        raise


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    begin = sub.add_parser('start')
    begin.add_argument('--capsule', required=True)
    begin.add_argument('--transcript', help='Exact native session JSONL path for a custom session location')
    begin.add_argument('--timeout', type=float, default=300)
    controller = sub.add_parser('run')
    controller.add_argument('--request', required=True)
    sub.add_parser('contract', help='print the cross-process contract version for callers such as Nakama')
    args = parser.parse_args()
    if args.command == 'contract':
        print(json.dumps({'input_lock': INPUT_LOCK_CONTRACT, 'agents': SUPPORTED_AGENTS, 'hosts': SUPPORTED_HOSTS}))
        return
    host()
    require(args.command != 'start' or 0 < args.timeout <= 600, 'timeout must be in (0, 600] seconds')
    (start if args.command == 'start' else run)(args)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(f'long-task: {type(error).__name__}: {error}', file=sys.stderr)
        sys.exit(1)
