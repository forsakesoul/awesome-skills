"""Isolated Herdr/session fixtures; never start a real agent or call a model."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'long-task/scripts/compact.py'
FAKE = r'''#!/usr/bin/env python3
from datetime import datetime, timezone
import json, os, pathlib, sys
root = pathlib.Path(os.environ['COMPACT_FIXTURE'])
config = json.loads((root / 'config.json').read_text())
args = sys.argv[1:]
if args[:2] == ['agent', 'get']:
    phase = config.get('mode', '').removeprefix('cancel_before_')
    if phase in ['compact_sending', 'restore_sending']:
        for state in (root / 'state/long-task/compactions').glob('*/state.json'):
            if json.loads(state.read_text()).get('phase') == phase:
                event = config['cancel_event']
                event['timestamp'] = datetime.now(timezone.utc).isoformat()
                with pathlib.Path(config['transcript']).open('a') as out:
                    out.write(json.dumps(event) + '\n')
    print(json.dumps({'result': {'agent': config['agent']}}))
elif args[:2] == ['pane', 'get']:
    print(json.dumps({'result': {'pane': {'terminal_id': config['agent']['terminal_id'],
                                          'scroll': {'offset_from_bottom': 0}}}}))
elif args[:2] == ['pane', 'read']:
    stage = 'restore' if (root / 'calls.jsonl').exists() else 'compact'
    kind = config['agent']['agent']
    print(config.get('screen_' + stage, {
        'claude': '────────\n❯\xa0\n────────', 'pi': '────────\n\x1b[0m\x1b[7m \x1b[0m    \n────────',
        'agy': '────────\n\x1b[0m\x1b[38;2;66;133;244m>\x1b[0m\n────────',
        'codex': '\x1b[48;5;8m       \x1b[0m\n\x1b[1m›\x1b[0m \x1b[2mAsk anything\x1b[0m\n\x1b[48;5;8m       \x1b[0m'
    }[kind]))
elif args[:2] == ['agent', 'prompt']:
    with (root / 'calls.jsonl').open('a') as out:
        out.write(json.dumps(args) + '\n')
    mode = config.get('mode', 'success')
    if args[-1] == '/compact':
        if mode == 'compact_error':
            print(json.dumps({'error': {'code': 'timeout'}}), file=sys.stderr)
            sys.exit(1)
        if mode != 'stall':
            kind = config['agent']['agent']
            now = datetime.now(timezone.utc).isoformat()
            if kind == 'codex': event = {'type': 'compacted', 'payload': {'message': 'summary', 'replacement_history': []}}
            elif kind == 'pi': event = {'type': 'compaction', 'id': 'compact-new', 'summary': 'summary', 'firstKeptEntryId': 'kept', 'tokensBefore': 10000}
            elif kind == 'agy':
                existing = [json.loads(l) for l in pathlib.Path(config['transcript']).read_text().splitlines() if l.strip()]
                next_step = max((r.get('step_index', -1) for r in existing), default=-1) + 1
                event = {'step_index': next_step + 1, 'source': 'SYSTEM', 'type': 'CHECKPOINT', 'status': 'DONE',
                         'created_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                         'input_tokens': 12000, 'cache_read_tokens': 300000, 'output_tokens': 500, 'content': 'summary'}
            else: event = {'type': 'system', 'subtype': 'compact_boundary', 'sessionId': 'session-test', 'compactMetadata': {'trigger': 'manual'}}
            if mode == 'large_codex':
                event['payload']['replacement_history'] = [{'text': 'x' * (6 * 1024 * 1024)}]
            if kind != 'agy':
                event['timestamp'] = now
            with pathlib.Path(config['transcript']).open('a') as out:
                if kind == 'claude':
                    out.write(json.dumps({'type': 'user', 'timestamp': now, 'sessionId': 'session-test', 'isCompactSummary': True, 'message': {'role': 'user', 'content': 'generated summary'}}) + '\n')
                if kind == 'agy':
                    # agy records /compact itself as a USER_INPUT before CHECKPOINT.
                    out.write(json.dumps({'step_index': next_step, 'source': 'USER_EXPLICIT', 'type': 'USER_INPUT', 'status': 'DONE',
                                          'created_at': event['created_at'], 'content': '<USER_REQUEST>\n/compact\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\n</ADDITIONAL_METADATA>'}) + '\n')
                out.write(json.dumps(event) + '\n')
                if kind == 'claude':
                    # Claude Code 2.1.321 records the local /compact command around the boundary; none starts a turn.
                    for extra in [{'isMeta': True, 'message': {'role': 'user', 'content': '<local-command-caveat>The command below was run directly in Claude Code.</local-command-caveat>'}},
                                  {'message': {'role': 'user', 'content': '<command-name>/compact</command-name>\n            <command-message>compact</command-message>'}},
                                  {'message': {'role': 'user', 'content': '<local-command-stdout>\x1b[2mCompacted (ctrl+o to see full summary)\x1b[22m</local-command-stdout>'}}]:
                        out.write(json.dumps({'type': 'user', 'timestamp': now, 'sessionId': 'session-test', **extra}) + '\n')
                if mode == 'cancel_after_compact':
                    config['cancel_event']['timestamp'] = now
                    out.write(json.dumps(config['cancel_event']) + '\n')
    elif mode == 'restore_error':
        print(json.dumps({'error': {'code': 'timeout'}}), file=sys.stderr)
        sys.exit(1)
    print(json.dumps({'result': {'submitted': True}}))
else:
    sys.exit(2)
'''
# Rex host fake: answers rex CLI calls from the same config and forwards prompts to the Herdr fake, which
# writes the native transcript events.
FAKE_REX = r'''#!/usr/bin/env python3
import json, os, pathlib, re, subprocess, sys, urllib.parse
root = pathlib.Path(os.environ['COMPACT_FIXTURE'])
assert sys.argv[1] == '--autostart=false'
args = sys.argv[2:]
herdr = lambda *a: subprocess.run([str(root / 'herdr'), *a], capture_output=True, text=True)
agent = json.loads(herdr('agent', 'get', 'x').stdout)['result']['agent']
block, session = 'block:b1', 'session:s1'
screen = lambda: herdr('pane', 'read', block).stdout.rstrip('\n')
out = None
if args == ['whoami', '--json']:
    out = {'block_id': block}
elif args == ['api', 'call', 'session.list']:
    out = {'sessions': [{'session_id': 'session:s0'}, {'session_id': session}]}
elif args[:3] == ['api', 'call', '-s'] and args[4] == 'session.list_blocks':
    out = {'blocks': [{'block_id': block}] if args[3] == session else []}
elif args[:6] == ['block', 'call', '-s', session, '-b', block]:
    out = {'program_status': {'records': [{'app': {'claude': 'claude-code', 'pi': 'pi'}[agent['agent']],
                                           'state': agent['agent_status'], 'owner': {'pid': 4242}}]},
           'process': {'child': {'pid': 77, 'name': 'login', 'cwd': '/'}, 'foreground': {'pid': 4242, 'name': 'node'}},
           'pwd': {'pwd': 'file://host' + urllib.parse.quote(agent['cwd'])},
           'program_resume_records': {'records': [{'program': 'pi', 'owner': {'pid': 4242},
                                                   'command': ['pi', '--session', agent['agent_session']['value']]}]},
           'size': {'rows': len(screen().split('\n'))}}[args[6]]
elif args == ['capture', '-s', session, '-b', block, '--format', 'vt']:
    vt = re.sub(' {2,}', lambda m: f'\x1b[{len(m[0])}C', screen()).replace('\n', '\r\n')
    print('\x1b]0;title\x07history\r\n' + vt + '\r\n', end='')
    sys.exit(0)
elif args == ['api', 'call', '-s', session, 'block.event', '-']:
    event = json.load(sys.stdin)
    assert event['block_id'] == block and event['event']['type'] == 'paste'
    (root / 'pasted.txt').write_text(event['event']['payload']['text'])
    out = {}
elif args == ['send-key', '-s', session, '-b', block, 'enter']:
    result = herdr('agent', 'prompt', block, (root / 'pasted.txt').read_text())
    sys.exit(result.returncode)
else:
    sys.exit(3)
print(json.dumps(out))
'''


class AutoCompact(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pids = []
        self.addCleanup(self.stop_controllers)
        self.fake = self.root / 'herdr'
        self.fake.write_text(FAKE)
        self.fake.chmod(0o700)
        inherited = {k: v for k, v in os.environ.items() if not k.startswith(('REX_', 'HERDR_'))}
        self.env = {**inherited, 'HOME': str(self.root), 'XDG_STATE_HOME': str(self.root / 'state'),
                    'HERDR_ENV': '1', 'HERDR_PANE_ID': 'w1:p1', 'HERDR_BIN_PATH': str(self.fake),
                    'COMPACT_FIXTURE': str(self.root)}
        self.capsule = self.root / 'capsule.json'
        self.capsule.write_text(json.dumps({'role': 'advisor', 'task_id': 'task-test', 'instance': 'A1',
                                            'resume_mode': 'wait', 'context': 'Read-only. Waiting for Owner; preserve request A1-003.'}))
        self.configure()

    def stop_controllers(self):
        for pid, request in self.pids:
            try:
                command = subprocess.run(['ps', '-p', str(pid), '-o', 'args='],
                                         text=True, capture_output=True).stdout
                if str(SCRIPT) in command and str(request) in command and 'run --request' in command:
                    os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def configure(self, kind='codex', mode='success'):
        self.kind = kind
        self.step_index = 0
        session = '5f669d45-4ec9-42ec-bf6d-d11e34583d8d' if kind == 'agy' else 'session-test'
        if kind == 'agy':
            self.native = self.root / '.gemini/antigravity-cli/brain' / session / '.system_generated/logs/transcript.jsonl'
            self.native.parent.mkdir(parents=True, exist_ok=True)
            header = {'step_index': 0, 'source': 'USER_EXPLICIT', 'type': 'USER_INPUT', 'status': 'DONE',
                      'created_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                      'content': '<USER_REQUEST>\ninit\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\n</ADDITIONAL_METADATA>'}
            self.step_index = 1
        else:
            self.native = self.root / 'session-test.jsonl'
            header = {'type': 'session_meta', 'payload': {'id': 'session-test'}} if kind == 'codex' else (
                {'type': 'session', 'id': 'session-test', 'cwd': str(self.root)} if kind == 'pi' else
                {'type': 'system', 'sessionId': 'session-test'})
        self.native.write_text(json.dumps(header) + '\n')
        self.config = {'agent': {'name': 'advisor', 'pane_id': 'w1:p1', 'terminal_id': 'term-test',
                                'agent': kind, 'agent_session': {'value': session},
                                'agent_status': 'working', 'interactive_ready': False, 'cwd': str(self.root)},
                       'mode': mode, 'transcript': str(self.native), 'cancel_event': self.message('user', 'cancel')}
        self.write_config()

    def write_config(self):
        temporary = self.root / 'config.tmp'
        temporary.write_text(json.dumps(self.config))
        temporary.replace(self.root / 'config.json')

    def command(self, *args, env=None):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.root,
                              env=env or self.env, text=True, capture_output=True, timeout=15)

    def start(self, timeout=4):
        result = self.command('start', '--capsule', str(self.capsule), '--transcript', str(self.native), '--timeout', str(timeout))
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.directory = Path(output['request'])
        self.pids.append((output['controller_pid'], self.directory))
        self.marker = output['ready_marker']
        return output

    def message(self, role, content):
        if self.kind == 'agy':
            idx = self.step_index
            self.step_index += 1
            now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            if role == 'user':
                return {'step_index': idx, 'source': 'USER_EXPLICIT', 'type': 'USER_INPUT', 'status': 'DONE',
                        'created_at': now, 'content': f'<USER_REQUEST>\n{content}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\n</ADDITIONAL_METADATA>'}
            return {'step_index': idx, 'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'status': 'DONE',
                    'created_at': now, 'model': 'gemini-4-hydrogen-low', 'content': content}
        event = {'timestamp': datetime.now(timezone.utc).isoformat()}
        if self.kind == 'codex':
            event.update(type='response_item', payload={'type': 'message', 'role': role, 'channel': 'final', 'content': [{'type': 'output_text' if role == 'assistant' else 'input_text', 'text': content}]})
        else:
            event.update(type='message' if self.kind == 'pi' else role, sessionId='session-test',
                         message={'role': role, 'stopReason': 'stop', 'content': [{'type': 'text', 'text': content}]})
        return event

    def append(self, event):
        with self.native.open('a') as out:
            out.write(json.dumps(event) + '\n')

    def ready(self):
        self.append(self.message('assistant', self.marker))
        self.config['agent']['agent_status'] = 'idle'
        if 'interactive_ready' in self.config['agent']:
            self.config['agent']['interactive_ready'] = True
        self.write_config()

    def wait(self, phase, limit=10):
        until = time.monotonic() + limit
        while time.monotonic() < until:
            state = json.loads((self.directory / 'state.json').read_text())
            if state['phase'] == phase:
                return state
            if state['phase'] == 'blocked' and phase != 'blocked':
                self.fail(str(state))
            time.sleep(0.05)
        self.fail((self.directory / 'controller.log').read_text())

    def calls(self):
        p = self.root / 'calls.jsonl'
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []

    def lock(self):
        return Path(json.loads((self.directory / 'request.json').read_text())['lock'])

    def assert_lock_kept(self):
        state = self.wait('blocked')
        self.assertIs(state['lock_released'], False)
        self.assertTrue(self.lock().is_dir())
        return state

    def assert_released_and_restartable(self):
        until = time.monotonic() + 10
        while not (state := self.wait('blocked')).get('lock_released') and time.monotonic() < until:
            time.sleep(0.05)
        self.assertIs(state.get('lock_released'), True)
        self.assertFalse(self.lock().exists())
        self.assertEqual(self.calls(), [], 'released only when nothing was ever submitted')
        released = self.directory.name
        self.configure(self.kind)
        self.start(timeout=20)
        repeat = self.command('start', '--capsule', str(self.capsule), '--transcript', str(self.native))
        self.assertIn(self.directory.name, repeat.stderr)
        self.assertNotIn(released, repeat.stderr)
        self.ready()
        self.wait('restore_sent', limit=20)
        self.assertEqual(len(self.calls()), 2)
        return state

    def test_input_lock_contract_matches_nakama_golden_digests(self):
        # Same fixed inputs and expected values as Nakama's compactgate_test.go; change both repos together.
        sys.path.insert(0, str(SCRIPT.parent))
        import compact
        cases = [
            ({'pane_id': 'w1:p2', 'terminal_id': 'term_1', 'session': 's-1'},
             'b06b6c79107bb0560db34fb8f15dff57ce519950acda9dd6788c2ac87aca54c3'),
            ({'pane_id': 'w1:p2', 'terminal_id': 'term_1',
              'session': '/Users/\u4e2d\u6587/.pi/agent/sessions/--x--/a_\U0001F600"\\\n\x7f.jsonl'},
             '9ab706f0010274ca813c11cdd733f83be30f12139453c182db3d31f82b86cd7b'),
        ]
        for identity, expected in cases:
            self.assertEqual(compact.identity_digest(identity), expected)
        result = self.command('contract', env={k: v for k, v in self.env.items() if k != 'HERDR_ENV'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'input_lock': 1, 'agents': ['claude', 'codex', 'pi', 'agy'],
                                                     'hosts': ['herdr', 'rex']})

    def test_start_waits_for_the_shared_input_lock(self):
        import fcntl
        sys.path.insert(0, str(SCRIPT.parent))
        import compact
        identity = {'pane_id': 'w1:p1', 'terminal_id': 'term-test', 'session': 'session-test'}
        input_dir = self.root / 'state/long-task/compactions/input'
        input_dir.mkdir(parents=True, mode=0o700)
        path = input_dir / (compact.identity_digest(identity) + '.lock')
        with open(path, 'a') as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)  # a Nakama delivery is between its last check and its submit
            began = time.monotonic()
            result = self.command('start', '--capsule', str(self.capsule), '--transcript', str(self.native))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('input lock busy', result.stderr)
            self.assertGreater(time.monotonic() - began, 5)
            self.assertFalse((self.root / 'state/long-task/compactions/locks' / compact.identity_digest(identity)).exists(),
                             'no compaction lock while a delivery holds the input lock')
        self.start()  # released: start proceeds and creates the compaction lock
        self.assertTrue((self.root / 'state/long-task/compactions/locks' / compact.identity_digest(identity)).is_dir())
        self.assertTrue(path.exists(), 'the input lock file is never removed')

    def test_each_host_compacts_once_then_restores_same_role(self):
        for kind in ['codex', 'claude', 'pi', 'agy']:
            with self.subTest(kind=kind):
                self.configure(kind)
                (self.root / 'calls.jsonl').unlink(missing_ok=True)
                self.start()
                time.sleep(0.15)
                self.assertEqual(self.calls(), [], 'never inject into the current model turn')
                self.ready()
                self.wait('restore_sent')
                calls = self.calls()
                self.assertEqual([c[2] for c in calls], ['w1:p1', 'w1:p1'])
                self.assertEqual(calls[0][-1], '/compact')
                self.assertIn('LONG_TASK_RESTORE', calls[1][-1])
                self.assertIn('wait', calls[1][-1])
                self.assertEqual(json.loads((self.directory / 'capsule.json').read_text())['role'], 'advisor')
                self.assertEqual((self.directory / 'capsule.json').stat().st_mode & 0o777, 0o600)
                self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)

    def rex_env(self):
        fake = self.root / 'rex'
        fake.write_text(FAKE_REX)
        fake.chmod(0o700)
        sessions = self.root / '.claude/sessions'
        sessions.mkdir(parents=True, exist_ok=True)
        (sessions / '4242.json').write_text(json.dumps({'pid': 4242, 'sessionId': 'session-test'}))
        env = {k: v for k, v in self.env.items() if not k.startswith('HERDR_')}
        return {**env, 'REX_BLOCK': 'block:b1', 'REX_BIN_DIR': str(self.root)}

    def test_rex_host_compacts_once_then_restores_same_role(self):
        self.env = self.rex_env()
        for kind in ['claude', 'pi']:
            with self.subTest(kind=kind):
                self.configure(kind)
                (self.root / 'calls.jsonl').unlink(missing_ok=True)
                self.start(timeout=20)  # each fake rex call spawns two interpreters
                request = json.loads((self.directory / 'request.json').read_text())
                self.assertEqual({k: request['identity'][k] for k in ['name', 'pane_id', 'terminal_id', 'session']},
                                 {'name': '', 'pane_id': 'block:b1', 'terminal_id': 'pid:77', 'session': 'session-test'})
                time.sleep(0.15)
                self.assertEqual(self.calls(), [], 'never inject into the current model turn')
                self.ready()
                self.wait('restore_sent', limit=20)
                calls = self.calls()
                self.assertEqual([c[2] for c in calls], ['block:b1', 'block:b1'])
                self.assertEqual(calls[0][-1], '/compact')
                self.assertIn('LONG_TASK_RESTORE', calls[1][-1])

    def test_rex_draft_blocks_submission(self):
        self.env = self.rex_env()
        self.configure('claude')
        self.config['screen_compact'] = '────────\n❯\xa0local draft\n────────'
        self.write_config()
        self.start(timeout=1.5)
        self.ready()
        self.assert_released_and_restartable()

    def test_rex_caller_mismatch_fails_before_control(self):
        env = {**self.rex_env(), 'REX_BLOCK': 'block:other'}
        self.configure('claude')
        result = self.command('start', '--capsule', str(self.capsule), env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('REX_BLOCK does not match', result.stderr)

    def test_rex_visible_screen_and_open_file_sessions_match_nakama(self):
        # Same fixture as Nakama's spec/conformance/v1/rex/terminal.json; change both repos together.
        sys.path.insert(0, str(SCRIPT.parent))
        import compact
        fixture = json.loads((ROOT / 'tests/fixtures/rex_terminal.json').read_text())
        for case in fixture['screen']:
            with self.subTest(case=case['name']):
                screen = compact.rex_visible(case['vt'], case['rows'])
                self.assertEqual(screen, case['screen'])
                if case.get('kind'):
                    self.assertEqual(compact.empty_composer(case['kind'], screen), case['name'].endswith('_empty'))
        for case in fixture['open_files']:
            with self.subTest(paths=case['paths']):
                self.assertEqual(compact.rex_open_session(case['kind'], case['paths']) or '', case['session'])

    def test_rex_pi_session_requires_unique_candidate(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import compact
        rec = lambda pid, sid, program='pi': {'program': program, 'owner': {'pid': pid}, 'command': ['pi', '--session', sid]}
        self.assertEqual(compact.rex_pi_session([rec(1, 'a'), rec(1, 'a'), rec(2, 'b')], 1), 'a')
        self.assertIsNone(compact.rex_pi_session([rec(1, 'a'), rec(1, 'b')], 1))
        self.assertIsNone(compact.rex_pi_session([rec(2, 'a'), rec(1, 'b', 'codex')], 1))

    def test_idle_and_old_compaction_never_prove_current_completion(self):
        self.configure(mode='stall')
        self.append({'type': 'compacted', 'timestamp': '2020-01-01T00:00:00Z', 'payload': {'message': 'old'}})
        self.start(timeout=2)
        self.ready()
        state = self.wait('blocked')
        self.assertEqual(state['stopped_at'], 'waiting_compaction')
        self.assertEqual(len(self.calls()), 1)
        self.assert_lock_kept()

    def test_readiness_timeout_records_the_unmet_condition(self):
        self.start(timeout=2)
        self.ready()
        self.config['agent']['interactive_ready'] = False
        self.write_config()
        state = self.wait('blocked')
        self.assertEqual(state['stopped_at'], 'waiting_ready')
        self.assertEqual(state['observation'], {'agent_status': 'idle', 'interactive_ready': False,
                                               'ready_marker_seen': True})
        self.assert_released_and_restartable()

    def test_real_claude_get_shape_without_optional_ready_field(self):
        self.configure('claude')
        self.config['agent'].pop('interactive_ready')
        self.config['agent'].update(completion_seq=3300, state_change_seq=3300,
                                    foreground_cwd=str(self.root))
        self.write_config()
        self.start(timeout=3)
        self.ready()
        self.wait('restore_sent')
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual(self.calls()[0][-1], '/compact')

    def test_claude_local_slash_command_is_not_new_input(self):
        # The TUI records /model, /compact ... as a user turn, but no agent turn starts.
        self.configure('claude')
        self.start()
        self.append(self.message('user', '<command-name>/model</command-name>\n<command-message>model</command-message>'))
        self.ready()
        self.wait('restore_sent')
        self.assertEqual(len(self.calls()), 2)

    def test_large_codex_record_restores_once_and_releases_lock(self):
        self.configure(mode='large_codex')
        self.start(timeout=6)
        self.ready()
        self.wait('restore_sent')
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][-1], '/compact')
        self.assertIn('LONG_TASK_RESTORE', calls[1][-1])
        request = json.loads((self.directory / 'request.json').read_text())
        self.assertFalse(Path(request['lock']).exists())

    def test_large_codex_record_cannot_hide_intervening_input(self):
        self.start()
        self.append(self.message('user', 'cancel'))
        self.append({'type': 'compacted', 'timestamp': datetime.now(timezone.utc).isoformat(),
                     'payload': {'message': 'x' * (3 * 1024 * 1024)}})
        self.ready()
        self.assertIn('new user input', self.wait('blocked')['error'])
        self.assertEqual(self.calls(), [])

    def test_large_codex_automatic_compaction_survives_more_large_records(self):
        self.start(timeout=8)
        self.append({'type': 'compacted', 'timestamp': datetime.now(timezone.utc).isoformat(),
                     'payload': {'replacement_history': ['x' * (3 * 1024 * 1024)]}})
        self.append({'type': 'world_state', 'timestamp': datetime.now(timezone.utc).isoformat(),
                     'payload': {'snapshot': 'y' * (3 * 1024 * 1024)}})
        self.ready()
        self.wait('restore_sent')
        self.assertEqual(len(self.calls()), 1)
        self.assertIn('LONG_TASK_RESTORE', self.calls()[0][-1])

    def test_large_codex_old_record_with_future_timestamp_is_not_reused(self):
        # Clock skew makes the timestamp alone insufficient. The old record also
        # exceeds the pre-request tail used to collect previous event hashes.
        self.append({'type': 'compacted', 'timestamp': '2099-01-01T00:00:00Z',
                     'payload': {'message': 'x' * (3 * 1024 * 1024)}})
        self.start()
        self.ready()
        self.wait('restore_sent')
        self.assertEqual([call[-1] for call in self.calls()[:-1]], ['/compact'])
        self.assertIn('LONG_TASK_RESTORE', self.calls()[-1][-1])

    def test_large_codex_split_utf8_record_requires_complete_evidence(self):
        import runpy
        compact = runpy.run_path(str(SCRIPT))
        start = self.native.stat().st_size
        event = {'type': 'compacted', 'timestamp': datetime.now(timezone.utc).isoformat(),
                 'payload': {'message': 'x' * (3 * 1024 * 1024) + '完成'}}
        data = json.dumps(event, ensure_ascii=False).encode()
        cut = data.index('完'.encode()) + 1
        with self.native.open('ab') as out:
            out.write(data[:cut])
            out.flush()
            self.assertEqual(compact['tail'](self.native, start), [])
            out.write(data[cut:] + b'\n')
        self.assertEqual(compact['tail'](self.native, start), [event])

    def test_large_codex_truncation_after_submission_keeps_lock(self):
        self.configure(mode='stall')
        self.append({'type': 'world_state', 'payload': {'snapshot': 'x' * (3 * 1024 * 1024)}})
        self.start(timeout=6)
        self.ready()
        self.wait('waiting_compaction')
        self.native.write_text('')
        state = self.assert_lock_kept()
        self.assertIn('transcript truncated', state['error'])
        self.assertEqual([call[-1] for call in self.calls()], ['/compact'])

    def test_large_codex_cancel_after_submission_prevents_restore(self):
        self.configure(mode='stall')
        self.start(timeout=6)
        self.ready()
        self.wait('waiting_compaction')
        self.append(self.message('user', 'cancel'))
        self.append({'type': 'compacted', 'timestamp': datetime.now(timezone.utc).isoformat(),
                     'payload': {'message': 'x' * (3 * 1024 * 1024)}})
        state = self.assert_lock_kept()
        self.assertIn('new user input', state['error'])
        self.assertEqual([call[-1] for call in self.calls()], ['/compact'])

    def test_fresh_automatic_compaction_is_reused(self):
        self.start()
        self.append({'type': 'compacted', 'timestamp': datetime.now(timezone.utc).isoformat(), 'payload': {'message': 'automatic'}})
        self.ready()
        self.wait('restore_sent')
        self.assertEqual(len(self.calls()), 1)
        self.assertNotEqual(self.calls()[0][-1], '/compact')

    def test_identity_change_and_new_input_stop_without_sending(self):
        for change in ['identity', 'input', 'checkpoint', 'blocked']:
            with self.subTest(change=change):
                self.configure()
                (self.root / 'calls.jsonl').unlink(missing_ok=True)
                self.start()
                self.ready()
                if change == 'identity':
                    self.config['agent']['terminal_id'] = 'other-terminal'
                    self.write_config()
                elif change == 'input':
                    self.append(self.message('user', 'cancel this task'))
                elif change == 'checkpoint':
                    (self.directory / 'capsule.json').write_text('{}')
                else:
                    self.config['agent']['agent_status'] = 'blocked'
                    self.write_config()
                self.assert_released_and_restartable()

    def test_uncertain_delivery_is_not_retried(self):
        for mode, expected in [('compact_error', 1), ('restore_error', 2), ('cancel_after_compact', 1)]:
            with self.subTest(mode=mode):
                self.configure(mode=mode)
                self.config['cancel_event'] = self.message('user', 'stop')
                self.write_config()
                (self.root / 'calls.jsonl').unlink(missing_ok=True)
                self.start()
                self.ready()
                self.assert_lock_kept()
                self.assertEqual(len(self.calls()), expected)
                repeat = self.command('run', '--request', str(self.directory))
                self.assertNotEqual(repeat.returncode, 0)
                self.assertEqual(len(self.calls()), expected)
                self.lock().rmdir()  # Test-fixture cleanup only; production never clears uncertain locks.

    def host_elsewhere(self):
        """The host reports another directory than the caller's repository."""
        repo_env = {**self.env, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
        for args in [['init', '-q', '-b', 'work'],
                     ['-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'x']]:
            subprocess.run(['git', '-C', str(self.root), *args], env=repo_env, check=True)
        outside = tempfile.TemporaryDirectory()  # outside the repository, so its Git snapshot would differ
        self.addCleanup(outside.cleanup)
        host_dir = Path(outside.name)
        self.config['agent']['cwd'] = str(host_dir)
        self.write_config()
        return host_dir

    def test_host_and_caller_directories_may_differ(self):
        for name in ['herdr', 'rex']:
            with self.subTest(host=name):
                if name == 'rex':
                    self.env = self.rex_env()
                self.configure('claude')
                (self.root / 'calls.jsonl').unlink(missing_ok=True)
                host_dir = self.host_elsewhere()
                self.start(timeout=20)
                request = json.loads((self.directory / 'request.json').read_text())
                self.assertEqual(request['cwd'], str(host_dir.resolve()))
                self.assertEqual(request['work_cwd'], str(self.root.resolve()))
                self.assertEqual(request['git']['branch'], 'work')
                self.ready()
                self.wait('restore_sent', limit=20)
                self.assertEqual(len(self.calls()), 2)

    def test_host_directory_change_stops_before_and_after_submission(self):
        host_dir = self.host_elsewhere()
        self.start()
        self.config['agent']['cwd'] = str(self.root)  # even moving to the caller's directory is a change
        self.write_config()
        self.ready()
        state = self.wait('blocked')
        self.assertEqual(state['error'], 'agent cwd changed')
        self.assertTrue(state['lock_released'])
        self.assertFalse(self.lock().exists())
        self.assertEqual(self.calls(), [])

        self.configure(mode='stall')  # /compact is submitted and no completion ever appears
        self.config['agent']['cwd'] = str(host_dir)
        self.write_config()
        self.start(timeout=20)
        self.ready()
        until = time.monotonic() + 10
        while not self.calls() and time.monotonic() < until:
            time.sleep(0.05)
        time.sleep(0.2)  # let the fake host finish writing its own state
        self.config = json.loads((self.root / 'config.json').read_text())
        self.config['agent']['cwd'] = str(self.root)
        self.write_config()
        state = self.assert_lock_kept()
        self.assertEqual(state['error'], 'agent cwd changed')
        self.assertEqual(len(self.calls()), 1)
        self.lock().rmdir()  # Test-fixture cleanup only.

    def test_native_composer_snapshots(self):
        sys.path.insert(0, str(SCRIPT.parent))
        from compact import empty_composer
        for kind, cases in json.loads((ROOT / 'tests/fixtures/composer.json').read_text()).items():
            for name, screen in cases.items():
                with self.subTest(kind=kind, name=name):
                    self.assertEqual(empty_composer(kind, screen), name == 'empty' or name.startswith('empty_'))

    def test_agy_transcript_lookup_messages_and_checkpoint_identity(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import compact
        self.configure('agy')
        self.config['agent'].pop('interactive_ready')
        self.write_config()
        # Default lookup without --transcript resolves ~/.gemini/antigravity-cli/brain/<uuid>/.system_generated/logs/transcript.jsonl.
        result = self.command('start', '--capsule', str(self.capsule), '--timeout', '4')
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.directory = Path(output['request'])
        self.pids.append((output['controller_pid'], self.directory))
        self.marker = output['ready_marker']
        # A tool-call PLANNER_RESPONSE containing the marker is not a final reply.
        self.append({'step_index': self.step_index, 'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'status': 'DONE',
                     'created_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                     'tool_calls': [{'name': 'run_command'}], 'content': self.marker})
        self.step_index += 1
        self.ready()
        self.wait('restore_sent')
        calls = self.calls()
        self.assertEqual([c[-1] for c in calls[:1]], ['/compact'])
        self.assertIn('LONG_TASK_RESTORE', calls[1][-1])

        # CHECKPOINT identity depends only on (step_index, created_at), so transcript rewrites keep the same identity.
        cp_a = {'step_index': 7, 'type': 'CHECKPOINT', 'status': 'DONE', 'created_at': '2026-12-05T15:58:03Z', 'content': 'v1'}
        cp_b = {'step_index': 7, 'type': 'CHECKPOINT', 'status': 'DONE', 'created_at': '2026-12-05T15:58:03Z', 'content': 'rewritten'}
        self.assertEqual(compact.compaction(cp_a, 'agy'), compact.compaction(cp_b, 'agy'))
        self.assertIsNotNone(compact.compaction(cp_a, 'agy'))
        self.assertEqual(compact.messages({'type': 'USER_INPUT', 'status': 'DONE', 'content': '<USER_REQUEST>\n/compact\n</USER_REQUEST>'}, 'agy'), ('', ''))
        self.assertEqual(compact.messages({'type': 'USER_INPUT', 'status': 'DONE', 'content': '<USER_REQUEST>\nhello\n</USER_REQUEST>'}, 'agy'), ('hello', ''))

    def test_draft_cleared_during_wait(self):
        self.configure('claude')
        self.config['screen_compact'] = '────────\n❯ draft\n────────'
        self.write_config()
        self.start(timeout=8)
        self.ready()
        self.wait('compact_sending')
        time.sleep(0.6)
        self.assertEqual(self.calls(), [])
        del self.config['screen_compact']
        self.write_config()
        self.wait('restore_sent')
        self.assertEqual(len(self.calls()), 2)

    def start_with_draft(self, stage):
        self.configure('claude')
        self.config['screen_' + stage] = '────────\n❯ 会议草稿\n第二行\n────────'
        self.write_config()
        self.start(timeout=3)
        self.ready()
        state = self.wait('blocked')
        self.assertIn('input', state['error'])
        self.assertNotIn('会议', json.dumps(state, ensure_ascii=False))
        return state

    def test_draft_before_compact(self):
        self.assertEqual(self.start_with_draft('compact')['stopped_at'], 'compact_sending')
        self.assert_released_and_restartable()

    def test_draft_before_restore(self):
        self.start_with_draft('restore')
        self.assertEqual(len(self.calls()), 1)
        self.assert_lock_kept()
        repeat = self.command('start', '--capsule', str(self.capsule), '--transcript', str(self.native))
        self.assertIn(self.directory.name, repeat.stderr)
        self.assertIn('blocked', repeat.stderr)

    def test_reused_compaction_releases_lock_when_restore_was_never_submitted(self):
        self.config['screen_compact'] = '\x1b[1m›\x1b[0m draft'
        self.write_config()
        self.start(timeout=3)
        self.append({'type': 'compacted', 'timestamp': datetime.now(timezone.utc).isoformat(), 'payload': {'message': 'automatic'}})
        self.ready()
        self.assertEqual(self.wait('blocked')['stopped_at'], 'restore_sending')
        self.assert_released_and_restartable()

    def test_lock_kept_when_blocked_state_cannot_be_written(self):
        self.start()
        until = time.monotonic() + 10
        while 'observation' not in json.loads((self.directory / 'state.json').read_text()):
            self.assertLess(time.monotonic(), until)
            time.sleep(0.05)
        (self.directory / 'state.tmp').touch()  # every later state write fails
        self.append(self.message('user', 'cancel this task'))
        log = self.directory / 'controller.log'
        while 'FileExistsError' not in log.read_text():
            self.assertLess(time.monotonic(), until)
            time.sleep(0.05)
        self.assertEqual(self.calls(), [])
        self.assertTrue(self.lock().is_dir())

    def test_duplicate_controller_and_request_are_rejected(self):
        self.start()
        time.sleep(0.1)
        repeat = self.command('run', '--request', str(self.directory))
        self.assertNotEqual(repeat.returncode, 0)
        repeat = self.command('start', '--capsule', str(self.capsule), '--transcript', str(self.native))
        self.assertNotEqual(repeat.returncode, 0)
        self.ready()
        self.wait('restore_sent')
        self.assertEqual(len(self.calls()), 2)

    def test_outside_herdr_and_wrong_session_fail_before_control(self):
        env = {**self.env, 'HERDR_ENV': ''}
        self.assertNotEqual(self.command('start', '--capsule', str(self.capsule), env=env).returncode, 0)
        self.native.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': 'wrong-session'}}) + '\n')
        result = self.command('start', '--capsule', str(self.capsule), '--transcript', str(self.native))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_absolute_session_path_cannot_be_overridden(self):
        self.config['agent']['agent_session']['value'] = str(self.native)
        self.write_config()
        other = self.root / 'other.jsonl'
        other.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': 'different-session'}}) + '\n')
        result = self.command('start', '--capsule', str(self.capsule), '--transcript', str(other))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('override differs', result.stderr)
        self.assertEqual(self.calls(), [])

    def test_input_is_rechecked_after_recording_each_send(self):
        for phase, count in [('compact_sending', 0), ('restore_sending', 1)]:
            with self.subTest(phase=phase):
                self.configure(mode='cancel_before_' + phase)
                (self.root / 'calls.jsonl').unlink(missing_ok=True)
                self.start()
                self.ready()
                state = self.wait('blocked')
                self.assertEqual(state['stopped_at'], phase)
                self.assertEqual(len(self.calls()), count)
                if count:
                    self.assert_lock_kept()
                    self.lock().rmdir()
                else:
                    self.assert_released_and_restartable()


if __name__ == '__main__':
    unittest.main()
