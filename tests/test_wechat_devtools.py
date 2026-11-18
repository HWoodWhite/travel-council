"""Launcher CLI regression tests; fake batches only, no IDE or GUI requests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import call, patch

from scripts import wechat_devtools as wd


class CliDiscoveryTests(unittest.TestCase):
    def test_invalid_explicit_path_does_not_fall_back_to_another_install(self):
        with patch.object(wd.shutil, "which") as which:
            with self.assertRaises(wd.WeChatDevToolsError):
                wd.find_cli(str(Path(tempfile.gettempdir()) / "missing-wechat-install/cli.bat"))
            which.assert_not_called()

    def test_only_generated_build_project_may_be_closed(self):
        with patch.object(wd, "_run_cli") as run:
            with self.assertRaises(wd.WeChatDevToolsError):
                wd.open_latest(Path("miniapp/dist/dev/mp-weixin"), Path("cli.bat"), Path("log.txt"))
            run.assert_not_called()

    def test_redaction_covers_cli_environment_and_access_tokens(self):
        with patch.dict(os.environ, {"WECHAT_DEVTOOLS_CLI_TOKEN": "example-private-token"}):
            output = wd._redact(
                'example-private-token --token=argument-secret '
                'Bearer bearer-secret {"access_token":"json-secret"}'
            )
        for secret in ("example-private-token", "argument-secret", "bearer-secret", "json-secret"):
            self.assertNotIn(secret, output)


class CliOutputTests(unittest.TestCase):
    def test_reconnect_notice_requires_the_requested_command_to_succeed(self):
        reconnect = "× IDE may already started at port 38264, trying to connect"
        cases = (
            (("open",), 0, [reconnect, "√ IDE server started successfully", "√ open"], True),
            (("close",), 0, [reconnect, "√ close"], True),
            (("cache", "--clean", "compile"), 0, [reconnect, "√ cleancache"], True),
            (("open",), 0, [reconnect, "√ IDE server started successfully"], False),
            (("open",), 0, [reconnect, "√ close"], False),
            (("open",), 1, [reconnect, "√ open"], False),
            (("open",), 0, [reconnect, "× permission denied", "√ open"], False),
            (("open",), 0, [reconnect, '{"success": false}', "√ open"], False),
            (("open",), 0, [reconnect + " (failed)", "√ open"], False),
        )
        with tempfile.TemporaryDirectory(prefix="travel-cli-output-") as directory:
            project = Path(directory)
            for command, status, lines, succeeds in cases:
                result = subprocess.CompletedProcess([], status, "\r\n".join(lines).encode("utf-8"))
                with self.subTest(command=command, status=status, lines=lines), \
                        patch.object(wd.subprocess, "run", return_value=result):
                    if succeeds:
                        self.assertTrue(wd._run_cli(Path("cli.bat"), project, command, project / "cli.log"))
                    else:
                        with self.assertRaises(wd.WeChatDevToolsError):
                            wd._run_cli(Path("cli.bat"), project, command, project / "cli.log")


@unittest.skipUnless(os.name == "nt", "Windows cmd quoting and classic batch behavior")
class WindowsBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp_context = tempfile.TemporaryDirectory(prefix="travel-council-cli-")
        self.temp = Path(self.temp_context.name).resolve()
        self.temp_parent = Path(tempfile.gettempdir()).resolve()
        self.assertEqual(self.temp.parent, self.temp_parent)
        self.addCleanup(self._cleanup)
        self.cli = self.temp / "工具 with spaces & ! 50%" / "cli.bat"
        self.cli.parent.mkdir()
        self.project = self.temp / "项目 with spaces & ! 100%" / "dist/build/mp-weixin"
        self.project.mkdir(parents=True)
        (self.project / "project.config.json").write_text("{}", encoding="utf-8")
        self.probe = self.temp / "probe.py"
        self.probe.write_text(
            "import json,os,sys\n"
            "mode=os.environ.get('WX_HELPER_TEST_MODE','argv')\n"
            "if mode=='argv':\n"
            " print(json.dumps({'args':sys.argv[1:],'api_url':os.environ.get('VITE_API_BASE_URL')}))\n"
            "elif mode=='error':\n"
            " print('[error] token required: '+os.environ.get('WECHAT_DEVTOOLS_CLI_TOKEN',''))\n"
            "elif mode=='close_cancel':\n"
            " print('[error] CLOSE_PROJECT_WINDOW_FAILED: close cancelled')\n"
            "elif mode=='not_open':\n"
            " print('[error] project window is not open')\n"
            "elif mode=='port_closed':\n"
            " print('[error] IDE service port disabled')\n",
            encoding="utf-8",
        )
        self.cli.write_bytes(
            b'@echo off\r\nchcp 65001 >nul\r\n'
            b'"%WX_HELPER_TEST_PYTHON%" "%WX_HELPER_TEST_PROBE%" %*\r\n'
            b'exit /b %ERRORLEVEL%\r\n'
        )
        self.environment = dict(
            os.environ,
            WX_HELPER_TEST_PYTHON=sys.executable,
            WX_HELPER_TEST_PROBE=str(self.probe),
        )

    def _cleanup(self):
        # Validate the actual absolute target before TemporaryDirectory recurses.
        self.assertEqual(self.temp.resolve().parent, self.temp_parent)
        self.temp_context.cleanup()

    def _invoke(self, command, *, project=None, environment=None):
        commandline, env = wd.windows_batch_command(
            self.cli, command, project=project,
            environment=self.environment if environment is None else environment,
        )
        result = subprocess.run(
            commandline, env=env, cwd=self.temp, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout.decode("utf-8", errors="replace"))
        return json.loads(result.stdout.decode("utf-8"))

    def test_actual_batch_receives_unicode_spaces_and_shell_characters_literally(self):
        result = self._invoke(("open",), project=self.project)
        self.assertEqual(result["args"], ["open", "--project", str(self.project), "--lang", "en"])

    def test_npm_build_preserves_supplied_environment_without_mutating_it(self):
        supplied = dict(self.environment, VITE_API_BASE_URL="http://127.0.0.1:8123")
        before = supplied.copy()
        result = self._invoke(("run", "build:mp-weixin"), environment=supplied)
        self.assertEqual(result["args"], ["run", "build:mp-weixin"])
        self.assertEqual(result["api_url"], "http://127.0.0.1:8123")
        self.assertEqual(supplied, before)

    def test_supplied_environment_cannot_override_quoted_path_channels(self):
        supplied = dict(self.environment)
        supplied[wd._CLI_ENV] = "untrusted-other-cli.bat"
        supplied[wd._PROJECT_ENV] = "untrusted-other-project"
        result = self._invoke(("open",), project=self.project, environment=supplied)
        self.assertEqual(result["args"][2], str(self.project))

    def test_arbitrary_commands_and_cache_storage_are_rejected(self):
        for command in (("run", "build:mp-weixin & calc"), ("cache", "--clean", "storage"), ("quit",)):
            with self.subTest(command=command), self.assertRaises(ValueError):
                wd.windows_batch_command(self.cli, command, project=self.project)

    def test_invalid_path_quotes_or_newlines_are_rejected(self):
        for text in ('bad"path', 'bad\npath'):
            with self.subTest(path=text), self.assertRaises(ValueError):
                wd.windows_batch_command(Path(text), ("open",), project=self.project)

    def test_explicit_cli_file_directory_and_environment_discovery(self):
        self.assertEqual(wd.find_cli(str(self.cli)), self.cli.resolve())
        self.assertEqual(wd.find_cli(str(self.cli.parent)), self.cli.resolve())
        with patch.dict(os.environ, {"WECHAT_DEVTOOLS_CLI": str(self.cli)}):
            self.assertEqual(wd.find_cli(), self.cli.resolve())

    def test_exit_zero_error_is_a_failure_and_credential_is_not_logged(self):
        env = dict(self.environment, WX_HELPER_TEST_MODE="error", WECHAT_DEVTOOLS_CLI_TOKEN="example-private-token")
        log = self.temp / "error.log"
        with patch.dict(os.environ, env), self.assertRaises(wd.WeChatDevToolsError) as raised:
            wd._run_cli(self.cli, self.project, ("open",), log)
        self.assertIn("WECHAT_DEVTOOLS_CLI_TOKEN", str(raised.exception))
        self.assertNotIn("example-private-token", log.read_text(encoding="utf-8"))

    def test_generic_close_failure_or_cancellation_is_not_treated_as_unopened(self):
        env = dict(self.environment, WX_HELPER_TEST_MODE="close_cancel")
        with patch.dict(os.environ, env), self.assertRaises(wd.WeChatDevToolsError):
            wd._run_cli(self.cli, self.project, ("close",), self.temp / "close-cancel.log")

    def test_explicit_unopened_target_is_harmless(self):
        env = dict(self.environment, WX_HELPER_TEST_MODE="not_open")
        with patch.dict(os.environ, env):
            self.assertFalse(wd._run_cli(self.cli, self.project, ("close",), self.temp / "not-open.log"))

    def test_service_port_failure_has_manual_settings_guidance(self):
        env = dict(self.environment, WX_HELPER_TEST_MODE="port_closed")
        with patch.dict(os.environ, env), self.assertRaises(wd.WeChatDevToolsError) as raised:
            wd._run_cli(self.cli, self.project, ("open",), self.temp / "port-closed.log")
        self.assertIn("服务端口", str(raised.exception))
        self.assertIn("安全设置", str(raised.exception))

    def test_compile_cache_is_cleared_while_target_is_open_before_cold_reopen(self):
        log = self.temp / "steps.log"
        with patch.object(wd, "_run_cli", return_value=True) as run, patch.object(wd.time, "sleep"):
            wd.open_latest(self.project, self.cli, log)
        self.assertEqual(run.call_args_list, [
            call(self.cli.resolve(), self.project.resolve(), ("open",), log.resolve()),
            call(self.cli.resolve(), self.project.resolve(), ("cache", "--clean", "compile"), log.resolve()),
            call(self.cli.resolve(), self.project.resolve(), ("close",), log.resolve()),
            call(self.cli.resolve(), self.project.resolve(), ("open",), log.resolve()),
        ])


if __name__ == "__main__":
    unittest.main()
