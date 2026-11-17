"""Backend ownership and data-preservation checks for the Windows launcher.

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
            'B_PLANNER_BACKEND': 'deepseek', 'TRAVEL_COUNCIL_DB_PATH': 'unrelated.db',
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
        self.assertEqual(env['TRAVEL_COUNCIL_DB_PATH'], str(self.database))
        self.assertEqual(env['PYTHONPATH'], str(self.root / 'backend'))
        for key in ('DEEPSEEK_API_KEY', 'AMAP_WEB_SERVICE_KEY', 'WECHAT_APP_SECRET'):
            self.assertEqual(env[key], '')
            self.assertNotIn(inherited[key], output.getvalue())
        self.assertEqual(env['PATH'], 'inherited-path')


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


class BackendUpdateTests(TemporaryLauncherCase):
    def test_source_change_is_detected_but_user_database_is_not_a_code_change(self):
        app = self.root / 'backend/app'
        app.mkdir(parents=True)
        source = app / 'main.py'
        source.write_text('version = 1', encoding='utf-8')
        before = launcher.backend_fingerprint({})
        self.database.write_bytes(b'new user trip')
        self.assertEqual(before, launcher.backend_fingerprint({}))
        source.write_text('version = 2', encoding='utf-8')
        self.assertNotEqual(before, launcher.backend_fingerprint({}))

    def test_map_mode_and_key_changes_require_restart_without_saving_plaintext_key(self):
        offline = launcher.backend_fingerprint({'B_PLANNER_ALLOW_ONLINE': '0'})
        online = launcher.backend_fingerprint({'B_PLANNER_ALLOW_ONLINE': '1', 'AMAP_WEB_SERVICE_KEY': 'fixture-key'})
        self.assertNotEqual(offline, online)
        self.assertNotIn('fixture-key', online)

    def test_map_limits_and_dotenv_changes_invalidate_the_running_configuration(self):
        self.assertNotEqual(launcher.backend_fingerprint({'AMAP_SEARCH_DAILY_LIMIT': '20'}),
                            launcher.backend_fingerprint({'AMAP_SEARCH_DAILY_LIMIT': '40'}))
        dotenv = self.root / 'backend/.env'
        dotenv.parent.mkdir(parents=True)
        dotenv.write_text('AMAP_REQUEST_INTERVAL=0.4', encoding='utf-8')
        before = launcher.backend_fingerprint({})
        dotenv.write_text('AMAP_REQUEST_INTERVAL=1.0', encoding='utf-8')
        self.assertNotEqual(before, launcher.backend_fingerprint({}))

    def test_unchanged_managed_backend_is_reused(self):
        state = {'fingerprint': launcher.backend_fingerprint({})}
        with mock.patch.object(launcher, 'existing_backend', return_value=True), \
                mock.patch.object(launcher, 'read_json', return_value=state), \
                mock.patch.object(launcher, 'stop_managed_backend') as stop:
            self.assertTrue(launcher.refresh_backend_if_needed({}))
        stop.assert_not_called()

    def test_legacy_or_changed_managed_backend_is_restarted(self):
        for state in ({}, {'fingerprint': 'old-code'}):
            with self.subTest(state=state), redirect_stdout(io.StringIO()), \
                    mock.patch.object(launcher, 'existing_backend', return_value=True), \
                    mock.patch.object(launcher, 'read_json', return_value=state), \
                    mock.patch.object(launcher, 'stop_managed_backend') as stop:
                self.assertFalse(launcher.refresh_backend_if_needed({}))
                stop.assert_called_once_with(state)

    def test_unknown_service_is_never_stopped_when_refreshing(self):
        with mock.patch.object(launcher, 'existing_backend', side_effect=launcher.LaunchError('unknown listener')), \
                mock.patch.object(launcher, 'stop_managed_backend') as stop:
            with self.assertRaises(launcher.LaunchError):
                launcher.refresh_backend_if_needed({})
        stop.assert_not_called()

    def test_changed_process_ownership_prevents_kill(self):
        with mock.patch.object(launcher, 'listener_pids', return_value=[999]), \
                mock.patch.object(launcher, 'is_managed_listener', return_value=False), \
                mock.patch.object(launcher.subprocess, 'run') as run:
            with self.assertRaises(launcher.LaunchError):
                launcher.stop_managed_backend({'pid': 123})
        run.assert_not_called()

    def test_online_map_is_explicit_and_uses_local_key_without_model_access(self):
        with mock.patch.dict(os.environ, {'AMAP_WEB_SERVICE_KEY': 'fixture-key', 'DEEPSEEK_API_KEY': 'fixture-model'}):
            offline = launcher.backend_environment()
            self.assertEqual(offline['B_PLANNER_ALLOW_ONLINE'], '0')
            self.assertEqual(offline['AMAP_WEB_SERVICE_KEY'], '')
            online = launcher.backend_environment({'online_places': True})
            self.assertEqual(online['B_PLANNER_ALLOW_ONLINE'], '1')
            self.assertEqual(online['AMAP_WEB_SERVICE_KEY'], 'fixture-key')
            self.assertEqual(online['DEEPSEEK_API_KEY'], '')

    def test_missing_map_key_keeps_launcher_offline(self):
        with mock.patch.dict(os.environ, {'AMAP_WEB_SERVICE_KEY': ''}):
            env = launcher.backend_environment({'online_places': True})
        self.assertEqual(env['B_PLANNER_ALLOW_ONLINE'], '0')

    @unittest.skipUnless(os.name == 'nt', 'Uses Windows OS locking')
    def test_exception_releases_the_os_lock(self):
        path = self.local / 'startup.lock'
        lock = launcher.StartupLock(path)
        with self.assertRaisesRegex(RuntimeError, 'simulated build error'):
            with lock:
                raise RuntimeError('simulated build error')
        self.assertTrue(lock.stream.closed)
        with launcher.StartupLock(path):
            pass


if __name__ == '__main__':
    unittest.main()
