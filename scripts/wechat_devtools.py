"""Windows WeChat DevTools CLI discovery and generated-project cold reload.

Uses only the installed classic CLI. It never enables automation, changes IDE
security settings, or clears account/storage/file/session caches. CLI success
acknowledges a request; it is not a runtime business-flow assertion.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Iterable


_CLI_ENV = "TRAVEL_COUNCIL_WECHAT_CLI_PATH"
_PROJECT_ENV = "TRAVEL_COUNCIL_WECHAT_PROJECT_PATH"
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class WeChatDevToolsError(RuntimeError):
    """An actionable launcher error without credentials or command output."""


def _as_cli(candidate: Path) -> Path | None:
    candidate = candidate.expanduser()
    # An executable or wechatide.cmd is a discovery hint, not the classic CLI.
    if candidate.is_dir():
        choices = (candidate / "cli.bat", candidate / "cli.cmd")
    elif candidate.name.casefold() in {"cli.bat", "cli.cmd"}:
        choices = (candidate,)
    else:
        choices = (candidate.parent / "cli.bat", candidate.parent / "cli.cmd")
    return next((path.resolve() for path in choices if path.is_file()), None)


def _registry_location(value: str) -> Path | None:
    value = os.path.expandvars(value.strip())
    if not value:
        return None
    quoted = re.match(r'^"([^"]+)"', value)
    if quoted:
        value = quoted.group(1)
    else:
        executable = re.match(r"^(.+?\.(?:exe|cmd|bat))(?:\s|,|$)", value, re.I)
        if executable:
            value = executable.group(1)
    path = Path(value)
    return path.parent if path.suffix.casefold() in {".exe", ".cmd", ".bat"} else path


def _registry_roots() -> Iterable[Path]:
    if os.name != "nt":
        return
    import winreg

    views = (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY)
    hives = (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)

    def query(key: object, name: str | None) -> str:
        try:
            value, _ = winreg.QueryValueEx(key, name)
            return value if isinstance(value, str) else ""
        except OSError:
            return ""

    for hive in hives:
        for view in views:
            for executable in (
                "wechatdevtools.exe", "wechatwebdevtools.exe", "微信开发者工具.exe"
            ):
                key_path = (
                    "Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + executable
                )
                try:
                    with winreg.OpenKey(hive, key_path, 0, winreg.KEY_READ | view) as key:
                        for value in (query(key, None), query(key, "Path")):
                            root = _registry_location(value)
                            if root:
                                yield root
                except OSError:
                    continue

            # Enumerate display names only; read paths from matching installations.
            uninstall = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
            try:
                with winreg.OpenKey(hive, uninstall, 0, winreg.KEY_READ | view) as root_key:
                    for index in range(winreg.QueryInfoKey(root_key)[0]):
                        try:
                            name = winreg.EnumKey(root_key, index)
                            with winreg.OpenKey(root_key, name) as key:
                                display_name = query(key, "DisplayName")
                                if not re.search(
                                    r"微信.*开发者工具|wechat.*devtools|wechatwebdevtools",
                                    display_name, re.I,
                                ):
                                    continue
                                for field in ("InstallLocation", "DisplayIcon", "UninstallString"):
                                    root = _registry_location(query(key, field))
                                    if root:
                                        yield root
                        except OSError:
                            continue
            except OSError:
                continue


def _looks_like_install(cli: Path) -> bool:
    root = cli.parent
    return any(path.exists() for path in (
        root / "resources/app.asar.unpacked/js/common/cli/index.js",
        root / "code/package.nw/package.json",
        root / "微信开发者工具.exe",
        root / "wechatdevtools.exe",
        root / "wechatwebdevtools.exe",
    ))


def find_cli(configured_path: str | None = None) -> Path:
    """Find classic cli.bat, respecting an explicit path or environment override.

    An override may identify the CLI, its install directory, or its main EXE.
    A configured-but-invalid location is reported rather than silently ignored.
    """
    override = configured_path or os.environ.get("WECHAT_DEVTOOLS_CLI")
    if override:
        cli = _as_cli(Path(override.strip().strip('"')))
        if cli:
            return cli
        raise WeChatDevToolsError(
            "找不到指定的微信开发者工具 CLI。请把 WECHAT_DEVTOOLS_CLI 设置为"
            "安装目录中的 cli.bat 完整路径。"
        )

    for command in ("wechatide.cmd", "cli.bat"):
        executable = shutil.which(command)
        if executable:
            cli = _as_cli(Path(executable))
            if cli and _looks_like_install(cli):
                return cli

    roots = list(_registry_roots())
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if base:
            roots.extend((
                Path(base) / "Tencent/微信web开发者工具",
                Path(base) / "Tencent/微信开发者工具",
                Path(base) / "WeChatDevTools",
            ))
    # A last, explicit fallback for the installation used by this workspace.
    roots.append(Path("D:/Apps/WeChatDevTools"))
    seen: set[str] = set()
    for root in roots:
        key = str(root).casefold()
        if key in seen:
            continue
        seen.add(key)
        cli = _as_cli(root)
        if cli and _looks_like_install(cli):
            return cli
    raise WeChatDevToolsError(
        "未找到微信开发者工具。请先安装并登录；若已安装，请设置环境变量 "
        "WECHAT_DEVTOOLS_CLI 为安装目录中的 cli.bat 完整路径。"
    )


def _redact(output: str) -> str:
    output = _ANSI.sub("", output)
    token = os.environ.get("WECHAT_DEVTOOLS_CLI_TOKEN")
    if token:
        output = output.replace(token, "[REDACTED]")
    output = re.sub(r"(?i)(Bearer\s+)\S+", r"\1[REDACTED]", output)
    output = re.sub(r"(?i)(--token(?:=|\s+))\S+", r"\1[REDACTED]", output)
    output = re.sub(
        r'(?i)(["\'](?:access_token|authToken|token|refresh_token)["\']\s*:\s*["\'])[^"\']*',
        r"\1[REDACTED]", output,
    )
    return re.sub(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+\b", "[REDACTED]", output)


def _failure_hint(output: str) -> str:
    lower = output.casefold()
    if "service port disabled" in lower or "服务端口已关闭" in output:
        return "请在微信开发者工具的“设置 → 安全设置”中开启“服务端口”，然后重试。"
    if any(word in lower for word in ("token required", "token auth", "token-required", "token-invalid")):
        return "工具要求 CLI 访问令牌；请通过 WECHAT_DEVTOOLS_CLI_TOKEN 环境变量配置后重试。"
    if any(word in lower for word in ("not login", "not logged", "login required", "login expired")) or any(
        word in output for word in ("请先登录", "未登录", "登录过期", "登录失效")
    ):
        return "请先在微信开发者工具中完成微信登录，然后重新运行启动脚本。"
    return "请查看日志中的工具错误；若工具弹出登录或关闭确认，请先处理该窗口后重试。"


def windows_batch_command(
    batch: Path, command: tuple[str, ...], *, project: Path | None = None,
    environment: dict[str, str] | None = None,
) -> tuple[str, dict[str, str]]:
    """Build a shell=False cmd invocation for a small set of fixed commands.

    Also supports npm.cmd ``run build:mp-weixin`` for the launcher. Arbitrary
    command text is rejected. Paths are not interpolated into shell syntax.
    The returned environment must be passed with the returned command string.
    """
    if os.name != "nt":
        raise WeChatDevToolsError("此批处理调用器仅适用于 Windows。")
    allowed = {
        ("open",), ("close",), ("cache", "--clean", "compile"),
        ("run", "build:mp-weixin"),
    }
    if command not in allowed:
        raise ValueError("Only fixed launcher commands may be passed to cmd.exe")
    if (project is None) != (command == ("run", "build:mp-weixin")):
        raise ValueError("WeChat commands require project; npm build does not")
    for value in (str(batch), str(project) if project is not None else ""):
        if any(character in value for character in ('"', "\0", "\r", "\n")):
            raise ValueError("Invalid control character or quote in batch path")
    env = (environment if environment is not None else os.environ).copy()
    env[_CLI_ENV] = str(batch)
    if project is not None:
        env[_PROJECT_ENV] = str(project)
    comspec = env.get("COMSPEC") or str(
        Path(env.get("SystemRoot", "C:/Windows")) / "System32/cmd.exe"
    )
    # Only static tokens enter cmd syntax. Do not list2cmdline the /c body:
    # cmd does not use the C escaping rules that function emits for quotes.
    body = f'""%{_CLI_ENV}%" {" ".join(command)}'
    if project is not None:
        body += f' --project "%{_PROJECT_ENV}%" --lang en'
    body += '"'
    args = subprocess.list2cmdline([comspec, "/d", "/v:off", "/s", "/c"]) + " " + body
    return args, env


def _run_cli(cli: Path, project: Path, command: tuple[str, ...], log_file: Path) -> bool:
    """Return False only for a harmless close of an unopened target project."""
    if os.name == "nt":
        args, env = windows_batch_command(cli, command, project=project)
        extra = {"creationflags": subprocess.CREATE_NO_WINDOW}
    else:
        args = [str(cli), *command, "--project", str(project), "--lang", "en"]
        env = os.environ.copy()
        extra = {}
    with log_file.open("a", encoding="utf-8") as log:
        log.write(f"\n[WeChat CLI] {' '.join(command)}\n")
        log.flush()
        try:
            result = subprocess.run(
                args, cwd=str(project), env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=60, check=False, **extra,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            log.write(f"CLI invocation failed: {type(error).__name__}\n")
            raise WeChatDevToolsError(
                f"微信开发者工具未能及时响应。请确认工具已安装、已登录且服务端口已开启。日志：{log_file}"
            ) from None
        output = _redact(result.stdout.decode("utf-8", errors="replace"))
        log.write(output + f"\n[exit code] {result.returncode}\n")
    # Some classic CLI handlers catch errors and still exit(0). Inspect markers.
    lines = [line.strip() for line in output.splitlines()]
    success_label = "cleancache" if command == ("cache", "--clean", "compile") else command[0]
    if result.returncode == 0 and f"√ {success_label}" in lines:
        # A live IDE can print this status before completing the requested command.
        lines = [line for line in lines if not re.fullmatch(
            r"× IDE may already started at port [0-9]+, trying to connect", line
        )]
    error_marker = any(re.match(r"(?i)(?:\[error\]|✖|×|error:)", line) for line in lines)
    error_json = re.search(r'"(?:success|ok)"\s*:\s*false', output)
    if result.returncode or error_marker or error_json:
        if command == ("close",) and any(word in output.casefold() for word in (
            "project not open", "project is not open",
            "project window is not open", "ide is not running", "ide not started",
        )):
            return False
        raise WeChatDevToolsError(
            f"微信开发者工具执行 {command[0]} 失败。{_failure_hint(output)} 日志：{log_file}"
        )
    return True


def open_latest(project: Path, cli: Path, log_file: Path) -> None:
    """Cold reopen only the generated dist/build/mp-weixin project.

    Compile cache is cleared while a matching window exists, then only that
    generated project is reopened. No authentication or Mini Program storage
    is cleared. A successful return acknowledges CLI requests, not successful
    business-page loading or the end of background IDE compilation.
    """
    project = project.expanduser().resolve()
    if tuple(part.casefold() for part in project.parts[-3:]) != ("dist", "build", "mp-weixin"):
        raise WeChatDevToolsError("仅允许重新打开生成目录 dist/build/mp-weixin，不关闭其他项目。")
    if not (project / "project.config.json").is_file():
        raise WeChatDevToolsError("微信构建目录缺少 project.config.json，请先完成小程序构建。")
    classic_cli = _as_cli(cli)
    if not classic_cli:
        raise WeChatDevToolsError("微信开发者工具 CLI 路径无效。")
    log_file = log_file.expanduser().resolve()
    log_file.parent.mkdir(parents=True, exist_ok=True)

    # The installed cache handler targets open windows only. Clearing after
    # close would appear successful while doing nothing on this IDE version.
    _run_cli(classic_cli, project, ("open",), log_file)
    _run_cli(classic_cli, project, ("cache", "--clean", "compile"), log_file)
    time.sleep(2)
    _run_cli(classic_cli, project, ("close",), log_file)
    time.sleep(2)
    _run_cli(classic_cli, project, ("open",), log_file)
    with log_file.open("a", encoding="utf-8") as log:
        log.write("\n已请求重新打开最新生成的小程序。运行和编译状态以开发者工具为准；未清除登录或小程序存储。\n")
