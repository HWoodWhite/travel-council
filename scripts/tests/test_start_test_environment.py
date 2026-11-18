"""Backend lifecycle, credential handling, and data checks for the Windows launcher.

All process/network/build operations are mocked. Files are temporary fixtures;
these tests never start, stop, or inspect an actual backend or database.
"""
from __future__ import annotations

from contextlib import nullcontext, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock
import warnings

import httpx


SCRIPTS = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    'start_test_environment_test_subject', SCRIPTS / 'start_test_environment.py')
launcher = importlib.util.module_from_spec(SPEC)
helper = types.ModuleType('wechat_devtools')
helper.find_cli = mock.Mock(side_effect=AssertionError('Unexpected CLI discovery'))
helper.open_latest = mock.Mock(side_effect=AssertionError('Unexpected GUI operation'))
helper_context = (nullcontext() if (SCRIPTS / 'wechat_devtools.py').is_file()
                  else mock.patch.dict(sys.modules, {'wechat_devtools': helper}))
sys.path.insert(0, str(SCRIPTS))
try:
    with helper_context:
        SPEC.loader.exec_module(launcher)
        import check_test_api_keys as api_probe
        import run_test_backend as backend_runner
finally:
    sys.path.remove(str(SCRIPTS))


class TemporaryLauncherCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='travel-launcher-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.local = self.root / '.local-test'
        self.local.mkdir()
        self.database = self.local / 'travel_council.db'
        self.state_file = self.local / 'backend-state.json'
        self.patchers = [
            mock.patch.object(launcher, 'ROOT', self.root),
            mock.patch.object(launcher, 'LOCAL', self.local),
            mock.patch.object(launcher, 'DATABASE', self.database),
            mock.patch.object(launcher, 'STATE', self.state_file),
        ]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def write_json(self, path, data):
        path.write_text(json.dumps(data), encoding='utf-8')


@unittest.skipUnless(os.name == 'nt', 'Uses the Windows command-line ownership parser')
class ManagedListenerTests(TemporaryLauncherCase):
    def setUp(self):
        super().setUp()
        self.pid = 101
        self.created = '2026-11-17T07:00:00.0000000Z'
        self.state = {'root': str(self.root), 'database': str(self.database),
                      'pid': self.pid, 'created': self.created}
        self.command = (
            f'"{self.root / "backend/.venv/Scripts/python.exe"}" -m uvicorn '
            f'app.main:app --app-dir "{self.root / "backend"}" '
            '--host 127.0.0.1 --port 8000')
        self.processes = {
            self.pid: {'ProcessId': self.pid, 'ParentProcessId': 99,
                       'Created': self.created, 'CommandLine': self.command,
                       'ExecutablePath': str(self.root / 'backend/.venv/Scripts/python.exe')},
            202: {'ProcessId': 202, 'ParentProcessId': self.pid,
                  'Created': '2026-11-17T07:00:01.0000000Z'},
            303: {'ProcessId': 303, 'ParentProcessId': 202,
                  'Created': '2026-11-17T07:00:02.0000000Z'},
        }

    def managed(self, listener=202, state=None):
        return launcher.is_managed_listener(
            listener, self.state if state is None else state,
            query=lambda pid: self.processes.get(pid),
            root=self.root, database=self.database)

    def test_direct_listener_with_matching_identity_is_managed(self):
        self.assertTrue(self.managed(self.pid))

    def test_venv_child_listener_is_managed(self):
        self.assertTrue(self.managed(202))

    def test_descendant_listener_is_managed(self):
        self.assertTrue(self.managed(303))

    def test_another_repository_is_not_managed(self):
        state = {**self.state, 'root': str(self.root / 'another-project')}
        self.assertFalse(self.managed(state=state))

    def test_another_database_is_not_managed(self):
        state = {**self.state, 'database': str(self.root / 'other.db')}
        self.assertFalse(self.managed(state=state))

    def test_reused_pid_with_different_creation_time_is_not_managed(self):
        self.processes[self.pid]['Created'] = '2026-11-18T07:00:00.0000000Z'
        self.assertFalse(self.managed())

    def test_missing_parent_process_is_not_managed(self):
        del self.processes[self.pid]
        self.assertFalse(self.managed())

    def test_listener_outside_the_recorded_process_tree_is_not_managed(self):
        self.processes[202]['ParentProcessId'] = 999
        self.assertFalse(self.managed())

    def test_cyclic_process_information_is_rejected(self):
        self.processes[202]['ParentProcessId'] = 303
        self.processes[303]['ParentProcessId'] = 202
        self.assertFalse(self.managed())

    def test_incomplete_or_invalid_state_is_rejected(self):
        for state in ({}, {**self.state, 'pid': 'not-an-integer'},
                      {**self.state, 'created': None}):
            with self.subTest(state=state):
                self.assertFalse(self.managed(state=state))

    def test_app_directory_must_match_exactly_not_just_share_a_prefix(self):
        self.processes[self.pid]['CommandLine'] = self.command.replace(
            str(self.root / 'backend') + '" --host',
            str(self.root / 'backend-other') + '" --host')
        self.assertFalse(self.managed())

    def test_virtualenv_path_does_not_prove_the_app_directory(self):
        self.processes[self.pid]['CommandLine'] = self.command.replace(
            '--app-dir "' + str(self.root / 'backend') + '"',
            '--app-dir "' + str(self.root / 'another-backend') + '"')
        self.assertFalse(self.managed())

    def test_asgi_target_must_match_exactly(self):
        self.processes[self.pid]['CommandLine'] = self.command.replace(
            'app.main:app ', 'app.main:application ')
        self.assertFalse(self.managed())


class ExistingBackendTests(TemporaryLauncherCase):
    def test_free_port_does_not_need_an_old_state_or_health(self):
        with mock.patch.object(launcher, 'listener_pids', return_value=[]), \
                mock.patch.object(launcher, 'read_json') as read, \
                mock.patch.object(launcher, 'healthy') as health:
            self.assertFalse(launcher.existing_backend())
        read.assert_not_called()
        health.assert_not_called()

    def test_unknown_service_cannot_impersonate_this_project_by_health(self):
        with mock.patch.object(launcher, 'listener_pids', return_value=[900]), \
                mock.patch.object(launcher, 'is_managed_listener', return_value=False), \
                mock.patch.object(launcher, 'healthy', return_value=True) as health, \
                mock.patch.object(launcher.subprocess, 'run') as run, \
                mock.patch.object(launcher.subprocess, 'Popen') as start:
            with self.assertRaisesRegex(launcher.LaunchError, '8000'):
                launcher.existing_backend()
        health.assert_not_called()
        run.assert_not_called()
        start.assert_not_called()

    def test_every_listener_must_belong_to_the_managed_process_tree(self):
        with mock.patch.object(launcher, 'listener_pids', return_value=[101, 999]), \
                mock.patch.object(launcher, 'is_managed_listener',
                                  side_effect=lambda pid, state: pid == 101), \
                mock.patch.object(launcher, 'healthy', return_value=True) as health:
            with self.assertRaises(launcher.LaunchError):
                launcher.existing_backend()
        health.assert_not_called()

    def test_managed_but_unhealthy_service_is_not_reused(self):
        with mock.patch.object(launcher, 'listener_pids', return_value=[101]), \
                mock.patch.object(launcher, 'is_managed_listener', return_value=True), \
                mock.patch.object(launcher, 'healthy', return_value=False):
            with self.assertRaisesRegex(launcher.LaunchError, '健康检查'):
                launcher.existing_backend()

    def test_managed_healthy_service_is_reused_without_starting_a_process(self):
        with mock.patch.object(launcher, 'listener_pids', return_value=[101, 202]), \
                mock.patch.object(launcher, 'is_managed_listener', return_value=True), \
                mock.patch.object(launcher, 'healthy', return_value=True), \
                mock.patch.object(launcher.subprocess, 'Popen') as start:
            self.assertTrue(launcher.existing_backend())
        start.assert_not_called()


class DatabaseInitializationTests(TemporaryLauncherCase):
    def setUp(self):
        super().setUp()
        self.python = self.root / 'backend/.venv/Scripts/python.exe'
        self.marker = self.local / 'database-initialized.json'
        self.data = b'existing trips and preferences fixture'

    def initialize(self):
        with redirect_stdout(io.StringIO()):
            launcher.initialize_database(self.python, {'AUTH_DEV_MODE': '1'})

    def test_existing_database_and_matching_marker_do_not_import_again(self):
        self.database.write_bytes(self.data)
        self.write_json(self.marker, {'database': str(self.database), 'initialized_at': 'before'})
        marker_before = self.marker.read_bytes()
        with mock.patch.object(launcher, 'run_logged') as command:
            self.initialize()
        command.assert_not_called()
        self.assertEqual(self.database.read_bytes(), self.data)
        self.assertEqual(self.marker.read_bytes(), marker_before)

    def test_existing_database_without_marker_is_preserved_on_success(self):
        self.database.write_bytes(self.data)
        with mock.patch.object(launcher, 'run_logged') as command:
            self.initialize()
        command.assert_called_once()
        args = command.call_args.args[0]
        self.assertIn('--database', args)
        self.assertEqual(args[args.index('--database') + 1], str(self.database))
        self.assertNotIn('--online', args)
        self.assertEqual(self.database.read_bytes(), self.data)
        self.assertEqual(json.loads(self.marker.read_text())['database'], str(self.database))

    def test_failed_initial_import_does_not_write_marker_or_delete_partial_database(self):
        def fail(*args, **kwargs):
            self.database.write_bytes(b'partial initialization fixture')
            raise launcher.LaunchError('Catalog initialization failed')
        with mock.patch.object(launcher, 'run_logged', side_effect=fail):
            with self.assertRaises(launcher.LaunchError):
                self.initialize()
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.database.read_bytes(), b'partial initialization fixture')

    def test_failed_import_preserves_an_existing_database(self):
        self.database.write_bytes(self.data)
        with mock.patch.object(launcher, 'run_logged',
                               side_effect=launcher.LaunchError('Import failed')):
            with self.assertRaises(launcher.LaunchError):
                self.initialize()
        self.assertEqual(self.database.read_bytes(), self.data)
        self.assertFalse(self.marker.exists())

    def test_missing_database_is_initialized_even_if_an_old_marker_exists(self):
        self.write_json(self.marker, {'database': str(self.database)})
        def initialize(*args, **kwargs):
            self.database.write_bytes(b'new initialized database fixture')
        with mock.patch.object(launcher, 'run_logged', side_effect=initialize) as command:
            self.initialize()
        command.assert_called_once()
        self.assertEqual(self.database.read_bytes(), b'new initialized database fixture')


class BackendEnvironmentTests(TemporaryLauncherCase):
    def test_process_settings_override_external_secrets_and_preserve_the_parent_environment(self):
        inherited = {
            'AUTH_DEV_MODE': '0', 'PLANNING_PROVIDER': 'mock',
            'B_PLANNER_BACKEND': 'deepseek', 'B_PLANNER_ALLOW_ONLINE': '1',
            'TRAVEL_COUNCIL_DB_PATH': 'unrelated.db',
            'DEEPSEEK_API_KEY': 'never-print-model-secret',
            'AMAP_WEB_SERVICE_KEY': 'never-print-map-secret',
            'WECHAT_APP_SECRET': 'never-print-wechat-secret',
            'PYTHONPATH': 'another-project', 'PATH': 'inherited-path',
        }
        output = io.StringIO()
        with mock.patch.dict(os.environ, inherited, clear=True), redirect_stdout(output):
            env = launcher.backend_environment()
            self.assertEqual(dict(os.environ), inherited)
        self.assertEqual(env['AUTH_DEV_MODE'], '1')
        self.assertEqual(env['PLANNING_PROVIDER'], 'b')
        self.assertEqual(env['B_PLANNER_BACKEND'], 'deterministic')
        self.assertEqual(env['B_PLANNER_ALLOW_ONLINE'], '0')
        self.assertEqual(env['TRAVEL_COUNCIL_DB_PATH'], str(self.database))
        self.assertEqual(env['PYTHONPATH'], str(self.root / 'backend'))
        for key in ('DEEPSEEK_API_KEY', 'AMAP_WEB_SERVICE_KEY', 'WECHAT_APP_SECRET'):
            self.assertEqual(env[key], '')
            self.assertNotIn(inherited[key], output.getvalue())
        self.assertEqual(env['PATH'], 'inherited-path')

    def test_backend_environment_does_not_inject_credentials_from_dotenv(self):
        dotenv = self.root / 'backend/.env'
        dotenv.parent.mkdir()
        dotenv.write_text('DEEPSEEK_API_KEY=dotenv-model-fixture\n'
                          'AMAP_WEB_SERVICE_KEY=dotenv-map-fixture\n'
                          'B_PLANNER_ALLOW_ONLINE=1\n', encoding='utf-8')
        env = launcher.backend_environment()
        self.assertEqual(env['DEEPSEEK_API_KEY'], '')
        self.assertEqual(env['AMAP_WEB_SERVICE_KEY'], '')
        self.assertEqual(env['B_PLANNER_ALLOW_ONLINE'], '0')


class CredentialInputTests(unittest.TestCase):
    def test_both_keys_are_read_without_echo_and_whitespace_is_stripped(self):
        with mock.patch.object(sys, 'stdin', isatty=lambda: True), \
                mock.patch.object(launcher, 'getpass', side_effect=['  sample-model  ', ' sample-map ']) as prompt:
            self.assertEqual(launcher.read_credentials(), ('sample-model', 'sample-map'))
        messages = [call.args[0] for call in prompt.call_args_list]
        self.assertEqual(len(messages), 2)
        self.assertIn('DeepSeek', messages[0])
        self.assertIn('高德', messages[1])

    def test_empty_keys_allow_an_offline_session(self):
        with mock.patch.object(sys, 'stdin', isatty=lambda: True), \
                mock.patch.object(launcher, 'getpass', side_effect=['', '   ']):
            self.assertEqual(launcher.read_credentials(), ('', ''))

    def test_non_interactive_input_does_not_prompt_or_echo(self):
        with mock.patch.object(sys, 'stdin', isatty=lambda: False), \
                mock.patch.object(launcher, 'getpass') as prompt:
            with self.assertRaises(launcher.LaunchError):
                launcher.read_credentials()
        prompt.assert_not_called()

    def test_getpass_cannot_fall_back_to_visible_input(self):
        def fallback(*_):
            warnings.warn('echo would be enabled', launcher.GetPassWarning)
            self.fail('Input must stop before echo is enabled.')

        with mock.patch.object(sys, 'stdin', isatty=lambda: True), \
                mock.patch.object(launcher, 'getpass', side_effect=fallback):
            with self.assertRaisesRegex(launcher.LaunchError, '无法隐藏输入'):
                launcher.read_credentials()

    def test_invalid_keys_fail_without_including_the_input_in_the_error(self):
        for invalid in ('sample invalid', 'sample\x01key', 'sample钥匙'):
            with self.subTest(invalid=invalid), mock.patch.object(sys, 'stdin', isatty=lambda: True), \
                    mock.patch.object(launcher, 'getpass', side_effect=[invalid, '']):
                with self.assertRaises(launcher.LaunchError) as raised:
                    launcher.read_credentials()
                self.assertNotIn(invalid, str(raised.exception))


class ProviderProbeTests(unittest.TestCase):
    deepseek_key = 'synthetic-deepseek-key'
    amap_key = 'synthetic-amap-key'

    def setUp(self):
        backend = str(SCRIPTS.parent / 'backend')
        paths = mock.patch.object(sys, 'path', [backend, *sys.path])
        paths.start()
        self.addCleanup(paths.stop)

    def check_keys(self, handler, deepseek='', amap=''):
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            return api_probe.check_keys(client, (deepseek, amap))

    def test_empty_keys_make_no_external_requests(self):
        handler = mock.Mock(side_effect=AssertionError('Network request for a skipped provider'))
        self.assertEqual(self.check_keys(handler), ['skipped', 'skipped'])
        handler.assert_not_called()

    def test_successful_checks_send_each_key_only_to_its_provider(self):
        def reply(request):
            if request.url.host == 'api.deepseek.com':
                self.assertEqual(request.method, 'POST')
                self.assertEqual(str(request.url), 'https://api.deepseek.com/chat/completions')
                self.assertEqual(request.headers.get('authorization'), 'Bearer ' + self.deepseek_key)
                self.assertNotIn(self.amap_key, str(request.headers))
                self.assertNotIn(self.deepseek_key.encode('ascii'), request.content)
                self.assertNotIn(self.amap_key.encode('ascii'), request.content)
                self.assertEqual(json.loads(request.content)['model'], 'synthetic-configured-model')
                return httpx.Response(200, json={'choices': [{'message': {'content': '{"ok":true}'}}]})
            self.assertEqual(request.method, 'GET')
            self.assertEqual(request.url.scheme, 'https')
            self.assertEqual(request.url.host, 'restapi.amap.com')
            self.assertEqual(request.url.path, '/v3/place/text')
            self.assertEqual(request.url.params.get('key'), self.amap_key)
            self.assertIsNone(request.headers.get('authorization'))
            self.assertNotIn(self.deepseek_key, str(request.url))
            return httpx.Response(200, json={'status': '1', 'infocode': '10000', 'pois': []})

        handler = mock.Mock(side_effect=reply)
        with mock.patch.dict(os.environ, {'DEEPSEEK_MODEL': 'synthetic-configured-model'}):
            self.assertEqual(self.check_keys(handler, self.deepseek_key, self.amap_key), ['ok', 'ok'])
        self.assertEqual(handler.call_count, 2)

    def test_deepseek_http_failures_are_mapped_without_reading_provider_error_text(self):
        for status, expected in ((401, 'auth'), (402, 'balance'), (429, 'rate_limit'), (503, 'unavailable')):
            with self.subTest(status=status):
                handler = mock.Mock(return_value=httpx.Response(status, json={'error': self.deepseek_key}))
                self.assertEqual(self.check_keys(handler, deepseek=self.deepseek_key), [expected, 'skipped'])
                handler.assert_called_once()

    def test_amap_http_200_error_is_a_failed_check(self):
        for infocode, expected in (('10001', 'auth'), ('10003', 'quota'), ('10014', 'rate_limit')):
            with self.subTest(infocode=infocode):
                handler = mock.Mock(return_value=httpx.Response(200, json={
                    'status': '0', 'infocode': infocode, 'info': self.amap_key,
                }))
                self.assertEqual(self.check_keys(handler, amap=self.amap_key), ['skipped', expected])
                handler.assert_called_once()

    def test_timeout_network_failure_and_malformed_json_are_sanitized(self):
        for error, expected in ((httpx.ReadTimeout(self.deepseek_key), 'timeout'),
                                (httpx.ConnectError(self.deepseek_key), 'network')):
            with self.subTest(expected=expected):
                handler = mock.Mock(side_effect=error)
                self.assertEqual(self.check_keys(handler, deepseek=self.deepseek_key, amap=self.amap_key),
                                 [expected, expected])

        handler = mock.Mock(return_value=httpx.Response(200, text='malformed provider response'))
        self.assertEqual(self.check_keys(handler, deepseek=self.deepseek_key, amap=self.amap_key),
                         ['invalid_response', 'invalid_response'])


class ProviderPreflightTests(TemporaryLauncherCase):
    def setUp(self):
        super().setUp()
        self.python = self.root / 'backend/.venv/Scripts/python.exe'
        self.credentials = ('synthetic-deepseek-key', 'synthetic-amap-key')
        self.env = {'DEEPSEEK_API_KEY': '', 'AMAP_WEB_SERVICE_KEY': ''}

    def test_passes_keys_to_probe_only_through_stdin(self):
        result = launcher.subprocess.CompletedProcess([], 0, b'["ok","ok"]\n', b'')
        with redirect_stdout(io.StringIO()), mock.patch.object(launcher.subprocess, 'run', return_value=result) as run:
            launcher.verify_api_keys(self.python, self.env, self.credentials)

        run.assert_called_once()
        args, kwargs = run.call_args
        self.assertEqual(json.loads(kwargs['input']), list(self.credentials))
        self.assertEqual(kwargs['env'], self.env)
        for key in self.credentials:
            self.assertNotIn(key, repr(args))
            self.assertNotIn(key, repr(kwargs['env']))

    def test_probe_failure_reports_provider_without_disclosing_output(self):
        for status, stdout in ((0, b'["auth","permission"]'),
                               (0, b'["ok","permission"]'),
                               (0, b'["auth","ok"]'),
                               (0, self.credentials[0].encode('ascii')),
                               (0, json.dumps(list(self.credentials)).encode('ascii')),
                               (1, self.credentials[1].encode('ascii'))):
            result = launcher.subprocess.CompletedProcess([], status, stdout, b'private diagnostics')
            with self.subTest(status=status, stdout=stdout), redirect_stdout(io.StringIO()), \
                    mock.patch.object(launcher.subprocess, 'run', return_value=result), \
                    self.assertRaises(launcher.LaunchError) as raised:
                launcher.verify_api_keys(self.python, self.env, self.credentials)
            message = str(raised.exception)
            if b'"auth"' in stdout:
                self.assertIn('DeepSeek', message)
            if b'"permission"' in stdout:
                self.assertIn('高德', message)
            for key in (*self.credentials, 'private diagnostics'):
                self.assertNotIn(key, message)

    @unittest.skipUnless(os.name == 'nt', 'Uses the Windows launcher entry point')
    def test_failed_verification_aborts_before_building_or_starting_services(self):
        with redirect_stdout(io.StringIO()), \
                mock.patch.object(launcher, 'preflight', return_value=(self.python, 'npm.cmd', self.root / 'cli.bat')), \
                mock.patch.object(launcher, 'existing_backend', return_value=False), \
                mock.patch.object(launcher, 'read_credentials', return_value=self.credentials), \
                mock.patch.object(launcher, 'backend_environment', return_value=self.env), \
                mock.patch.object(launcher, 'verify_api_keys', side_effect=launcher.LaunchError('probe failed')) as verify, \
                mock.patch.object(launcher, 'run_logged') as build, \
                mock.patch.object(launcher, 'initialize_database') as initialize, \
                mock.patch.object(launcher, 'start_backend') as start, \
                mock.patch.object(launcher, 'open_latest') as wechat:
            with self.assertRaisesRegex(launcher.LaunchError, 'probe failed'):
                launcher.launch()
        verify.assert_called_once_with(self.python, self.env, self.credentials)
        for step in (build, initialize, start, wechat):
            step.assert_not_called()


@unittest.skipUnless(os.name == 'nt', 'Uses the same Windows OS lock as the launcher')
class StartupLockTests(TemporaryLauncherCase):
    def test_overlapping_startups_are_refused_then_can_retry_after_release(self):
        path = self.local / 'startup.lock'
        first = launcher.StartupLock(path)
        second = launcher.StartupLock(path)
        with first:
            with self.assertRaises(launcher.LaunchError):
                second.__enter__()
            self.assertTrue(second.stream.closed)
        with launcher.StartupLock(path):
            pass

    def test_exception_releases_the_os_lock(self):
        path = self.local / 'startup.lock'
        lock = launcher.StartupLock(path)
        with self.assertRaisesRegex(RuntimeError, 'simulated build error'):
            with lock:
                raise RuntimeError('simulated build error')
        self.assertTrue(lock.stream.closed)
        with launcher.StartupLock(path):
            pass


class LegacyBackendStopTests(TemporaryLauncherCase):
    def test_changed_process_ownership_prevents_kill(self):
        with mock.patch.object(launcher, 'listener_pids', return_value=[999]), \
                mock.patch.object(launcher, 'is_managed_listener', return_value=False), \
                mock.patch.object(launcher.subprocess, 'run') as run:
            with self.assertRaises(launcher.LaunchError):
                launcher.stop_managed_backend({'pid': 123})
        run.assert_not_called()


class BackendSessionTests(TemporaryLauncherCase):
    def setUp(self):
        super().setUp()
        self.python = self.root / 'backend/.venv/Scripts/python.exe'
        self.credentials = ('sample-model-input', 'sample-map-input')
        with mock.patch.dict(os.environ, {'PATH': 'fixture-path'}, clear=True):
            self.env = launcher.backend_environment()
        self.pipe = io.BytesIO()
        self.process = mock.Mock(pid=123, stdin=mock.Mock(wraps=self.pipe))
        self.process.poll.return_value = None
        self.process.wait.side_effect = self.wait_for_exit
        self.start_process = self.start_patch(mock.patch.object(launcher.subprocess, 'Popen', return_value=self.process))
        self.start_patch(mock.patch.object(launcher, 'process_info', return_value={'Created': 'just-started'}))
        self.start_patch(mock.patch.object(launcher, 'listener_pids', side_effect=[[], [123]]))
        self.start_patch(mock.patch.object(launcher, 'is_managed_listener', return_value=True))
        self.start_patch(mock.patch.object(launcher, 'healthy', return_value=True))
        self.run = self.start_patch(mock.patch.object(launcher.subprocess, 'run'))

    def start_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def wait_for_exit(self, *args, **kwargs):
        self.assertTrue(self.pipe.closed)
        return 0

    def test_credentials_use_only_the_session_pipe_and_backend_exits_with_session(self):
        with launcher.start_backend(self.python, self.env, self.credentials):
            self.assertFalse(self.pipe.closed)
            payload = self.pipe.getvalue()
            self.assertTrue(payload.endswith(b'\n'))
            self.assertEqual(json.loads(payload), list(self.credentials))
            self.process.stdin.flush.assert_called()
            self.assertFalse(self.state_file.exists())
        self.process.wait.assert_called_once()
        self.run.assert_not_called()
        self.assertFalse(self.state_file.exists())
        log = (self.local / 'backend.log').read_text(encoding='utf-8')
        for key in self.credentials:
            self.assertNotIn(key, repr(self.start_process.call_args))
            self.assertNotIn(key, log)
        self.assertEqual(self.start_process.call_args.kwargs['stdin'], launcher.subprocess.PIPE)

    def test_testing_error_still_closes_the_session_pipe_and_waits_for_backend(self):
        with self.assertRaisesRegex(RuntimeError, 'simulated WeChat launch error'):
            with launcher.start_backend(self.python, self.env, self.credentials):
                raise RuntimeError('simulated WeChat launch error')
        self.process.wait.assert_called_once()
        self.run.assert_not_called()
        self.assertFalse(self.state_file.exists())

    def test_startup_failure_closes_the_session_pipe_before_returning(self):
        self.process.poll.return_value = 1
        with self.assertRaises(launcher.LaunchError):
            with launcher.start_backend(self.python, self.env, self.credentials):
                self.fail('The launcher must wait for a healthy backend.')
        self.assertTrue(self.pipe.closed)
        self.assertFalse(self.state_file.exists())


class BackendRunnerTests(unittest.TestCase):
    def test_passed_credentials_select_each_provider_independently(self):
        for deepseek in ('', 'synthetic-deepseek'):
            for amap in ('', 'synthetic-amap'):
                with self.subTest(deepseek=bool(deepseek), amap=bool(amap)):
                    pipe = io.BytesIO(json.dumps([deepseek, amap]).encode('ascii') + b'\n')
                    uvicorn = mock.Mock()
                    with mock.patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'ambient',
                                                      'AMAP_WEB_SERVICE_KEY': 'ambient'}), \
                            mock.patch.dict(sys.modules, {'uvicorn': uvicorn}), \
                            mock.patch.object(sys, 'stdin', buffer=pipe), \
                            mock.patch.object(backend_runner, 'Thread'), \
                            mock.patch.object(backend_runner.logging, 'getLogger'):
                        backend_runner.main()
                        self.assertEqual(os.environ['DEEPSEEK_API_KEY'], deepseek)
                        self.assertEqual(os.environ['AMAP_WEB_SERVICE_KEY'], amap)
                        self.assertEqual(os.environ['B_PLANNER_BACKEND'], 'deepseek' if deepseek else 'deterministic')
                        self.assertEqual(os.environ['B_PLANNER_ALLOW_ONLINE'], '1' if amap else '0')
                    uvicorn.Server.return_value.run.assert_called_once()


if __name__ == '__main__':
    unittest.main()
