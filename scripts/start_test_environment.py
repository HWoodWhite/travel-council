"""Windows local simulator launcher. Never pulls code or touches the normal DB."""
from __future__ import annotations

import json
import hashlib
import os
import ctypes
from pathlib import Path
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from urllib.request import ProxyHandler, build_opener

from wechat_devtools import find_cli, open_latest, windows_batch_command

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / '.local-test'
DATABASE = LOCAL / 'travel_council.db'
STATE = LOCAL / 'backend-state.json'
PORT = 8000
URL = f'http://127.0.0.1:{PORT}'
HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


class LaunchError(RuntimeError):
    pass


def read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise LaunchError(f'无法读取 {path}，请检查文件内容。') from error
    if not isinstance(value, dict):
        raise LaunchError(f'{path} 应包含一个 JSON 对象。')
    return value


def write_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


class StartupLock:
    """An OS lock is released on exit, including an interrupted launcher."""
    def __init__(self, path: Path):
        self.path = path
        self.stream = None

    def __enter__(self):
        import msvcrt
        self.stream = self.path.open('a+b')
        if self.path.stat().st_size == 0:
            self.stream.write(b'0')
            self.stream.flush()
        self.stream.seek(0)
        try:
            msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            self.stream.close()
            raise LaunchError('另一个启动窗口正在运行，请等待它完成；不需要重复点击。') from error
        return self

    def __exit__(self, *unused):
        import msvcrt
        self.stream.seek(0)
        msvcrt.locking(self.stream.fileno(), msvcrt.LK_UNLCK, 1)
        self.stream.close()


def powershell_json(source: str):
    executable = shutil.which('powershell.exe')
    if not executable:
        raise LaunchError('未找到 Windows PowerShell，无法确认本地服务的归属。')
    prefix = '[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); '
    result = subprocess.run([executable, '-NoProfile', '-NonInteractive', '-Command', prefix + source],
                            capture_output=True, encoding='utf-8', errors='replace',
                            creationflags=HIDDEN, timeout=25)
    if result.returncode:
        raise LaunchError('无法检查 Windows 进程或端口；请查看系统权限，未停止任何已有服务。')
    return json.loads(result.stdout.lstrip('\ufeff').strip() or 'null')


def listener_pids() -> list[int]:
    value = powershell_json(
        f'@(Get-NetTCPConnection -LocalPort {PORT} -State Listen -ErrorAction SilentlyContinue '
        '| Select-Object -ExpandProperty OwningProcess -Unique) | ConvertTo-Json -Compress')
    if value is None:
        return []
    return [int(item) for item in (value if isinstance(value, list) else [value])]


def process_info(pid: int) -> dict | None:
    return powershell_json(
        f"Get-CimInstance Win32_Process -Filter 'ProcessId = {int(pid)}' | "
        'Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine,'
        "@{Name='Created';Expression={$_.CreationDate.ToUniversalTime().ToString('o')}} "
        '| ConvertTo-Json -Compress')


def normalized(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def split_windows_command_line(command: str) -> list[str]:
    count = ctypes.c_int()
    parser = ctypes.windll.shell32.CommandLineToArgvW
    parser.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    parser.restype = ctypes.POINTER(ctypes.c_wchar_p)
    arguments = parser(command, ctypes.byref(count))
    if not arguments:
        return []
    try:
        return [arguments[index] for index in range(count.value)]
    finally:
        release = ctypes.windll.kernel32.LocalFree
        release.argtypes = [ctypes.c_void_p]
        release.restype = ctypes.c_void_p
        release(arguments)


def is_managed_listener(listener: int, state: dict, query=process_info,
                        root: Path = ROOT, database: Path = DATABASE) -> bool:
    """A health endpoint alone cannot identify the repository or its database."""
    try:
        if (normalized(state['root']) != normalized(root)
                or normalized(state['database']) != normalized(database)):
            return False
        pid = int(state['pid'])
        parent = query(pid)
        if not parent or parent['Created'] != state['created']:
            return False
        arguments = split_windows_command_line(parent.get('CommandLine') or '')
        if arguments[1:4] != ['-m', 'uvicorn', 'app.main:app']:
            return False
        if '--app-dir' not in arguments:
            return False
        app_dir = arguments.index('--app-dir') + 1
        if app_dir >= len(arguments) or normalized(arguments[app_dir]) != normalized(root / 'backend'):
            return False
        seen = set()
        current = int(listener)
        for _ in range(12):
            if current == pid:
                return True
            if current in seen or current <= 0:
                break
            seen.add(current)
            process = query(current)
            if not process:
                break
            current = int(process['ParentProcessId'])
    except (KeyError, TypeError, ValueError, OSError):
        return False
    return False


def healthy() -> bool:
    try:
        with build_opener(ProxyHandler({})).open(URL + '/health', timeout=2) as response:
            value = json.load(response)
            return (response.status == 200 and value.get('status') == 'ok'
                    and value.get('service') == 'travel-council-api')
    except (OSError, ValueError):
        return False


def existing_backend() -> bool:
    pids = listener_pids()
    if not pids:
        return False
    state = read_json(STATE)
    if any(not is_managed_listener(pid, state) for pid in pids):
        raise LaunchError(
            f'8000 端口被本启动脚本以外的服务占用（PID: {pids}）。\n'
            '没有自动关闭或复用它。请先停止你确认的旧服务，再重新双击启动。')
    if not healthy():
        raise LaunchError(f'本项目后端进程存在，但健康检查未通过。请查看 {LOCAL / "backend.log"}。')
    return True


def backend_environment(settings: dict | None = None) -> dict[str, str]:
    online = (settings or {}).get('online_places') is True
    map_key = os.environ.get('AMAP_WEB_SERVICE_KEY', '').strip() if online else ''
    if online and not map_key:
        from dotenv import dotenv_values
        map_key = str(dotenv_values(ROOT / 'backend/.env').get('AMAP_WEB_SERVICE_KEY') or '').strip()
    return dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8',
                PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(ROOT / 'backend'),
                TRAVEL_COUNCIL_DB_PATH=str(DATABASE), AUTH_DEV_MODE='1',
                PLANNING_PROVIDER='b', B_PLANNER_BACKEND='deterministic',
                DEEPSEEK_API_KEY='', AMAP_WEB_SERVICE_KEY=map_key, WECHAT_APP_SECRET='',
                B_PLANNER_ALLOW_ONLINE='1' if online and map_key else '0')


def backend_fingerprint(env: dict[str, str]) -> str:
    digest = hashlib.sha256()
    files = sorted((ROOT / 'backend/app').rglob('*.py'))
    files += [ROOT / 'backend/requirements.txt', ROOT / 'backend/.env', ROOT / 'scripts/start_test_environment.py']
    for path in files:
        if path.is_file():
            digest.update(str(path.relative_to(ROOT)).encode('utf-8'))
            digest.update(path.read_bytes())
    keys = {'AUTH_DEV_MODE', 'PLANNING_PROVIDER', 'B_PLANNER_BACKEND', 'B_PLANNER_ALLOW_ONLINE'}
    keys.update(key for key in env if key.startswith('AMAP_'))
    for key in sorted(keys):
        digest.update(key.encode('ascii'))
        digest.update(env.get(key, '').encode('utf-8'))
    return digest.hexdigest()


def stop_managed_backend(state: dict) -> None:
    pids = listener_pids()
    if not pids or any(not is_managed_listener(pid, state) for pid in pids):
        raise LaunchError('后端归属已变化，未关闭任何进程；请重新运行入口检查。')
    result = subprocess.run(['taskkill.exe', '/PID', str(int(state['pid'])), '/T', '/F'],
                            capture_output=True, creationflags=HIDDEN, timeout=15)
    if result.returncode:
        raise LaunchError('未能重启本项目旧后端，请检查权限后重新运行入口。')
    for _ in range(100):
        if not listener_pids():
            return
        time.sleep(.1)
    raise LaunchError('旧后端端口尚未释放，请稍后重新运行入口。')


def refresh_backend_if_needed(env: dict[str, str]) -> bool:
    if not existing_backend():
        return False
    state = read_json(STATE)
    if state.get('fingerprint') == backend_fingerprint(env):
        return True
    print('后端代码或配置已更新，重启本项目后端；已有测试数据会保留。', flush=True)
    stop_managed_backend(state)
    return False


def run_logged(arguments: list[str], log_path: Path, cwd: Path,
               env: dict[str, str], timeout: int = 300) -> None:
    command: list[str] | str = arguments
    if Path(arguments[0]).suffix.lower() in {'.cmd', '.bat'}:
        command, env = windows_batch_command(Path(arguments[0]), tuple(arguments[1:]), environment=env)
    with log_path.open('w', encoding='utf-8') as log:
        result = subprocess.run(command, cwd=cwd, env=env, stdout=log,
                                stderr=subprocess.STDOUT, creationflags=HIDDEN, timeout=timeout)
    if result.returncode:
        raise LaunchError(f'命令失败，未继续打开旧版小程序。请查看日志：{log_path}')


def initialize_database(python: Path, env: dict[str, str]) -> None:
    marker = LOCAL / 'database-initialized.json'
    if DATABASE.is_file() and read_json(marker).get('database') == str(DATABASE):
        return
    print('首次准备本地测试目录数据（离线），不会覆盖已有旅行……', flush=True)
    run_logged([str(python), str(ROOT / 'scripts/check_a.py'), '--database', str(DATABASE),
                '--report', str(LOCAL / 'catalog-check.json')], LOCAL / 'initialize.log', ROOT, env)
    write_json(marker, {'database': str(DATABASE), 'initialized_at': datetime.now(timezone.utc).isoformat()})


def start_backend(python: Path, env: dict[str, str]) -> None:
    # Recheck immediately before binding. A competing process is never killed.
    if listener_pids():
        raise LaunchError('构建期间8000端口被占用；请重新启动以检查归属。未停止任何服务。')
    with (LOCAL / 'backend.log').open('a', encoding='utf-8') as log:
        process = subprocess.Popen([str(python), '-m', 'uvicorn', 'app.main:app',
                                    '--app-dir', str(ROOT / 'backend'),
                                    '--host', '127.0.0.1', '--port', str(PORT)],
                                   cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=HIDDEN)
    identity = process_info(process.pid)
    if not identity:
        raise LaunchError(f'后端未启动成功，请查看 {LOCAL / "backend.log"}。')
    state = {'root': str(ROOT), 'database': str(DATABASE), 'pid': process.pid,
             'created': identity['Created'], 'url': URL, 'provider': 'b-deterministic',
             'fingerprint': backend_fingerprint(env)}
    write_json(STATE, state)
    for _ in range(100):
        if process.poll() is not None:
            break
        if healthy():
            pids = listener_pids()
            if pids and all(is_managed_listener(pid, state) for pid in pids):
                return
        time.sleep(.2)
    # Stop only the process tree just created by this invocation, never another listener.
    if process.poll() is None:
        current = process_info(process.pid)
        if current and current['Created'] == state['created']:
            subprocess.run(['taskkill.exe', '/PID', str(process.pid), '/T', '/F'],
                           capture_output=True, creationflags=HIDDEN, timeout=15)
    raise LaunchError(f'后端启动或归属检查未通过，请查看 {LOCAL / "backend.log"}。')


def preflight(settings: dict) -> tuple[Path, str, Path]:
    python = ROOT / 'backend/.venv/Scripts/python.exe'
    if not python.is_file():
        raise LaunchError('缺少 backend/.venv，请先按 docs/WINDOWS_TEST_START.md 安装后端依赖。')
    npm = shutil.which('npm.cmd')
    node = shutil.which('node.exe')
    if not npm or not node:
        raise LaunchError('未找到 Node.js/npm，请安装 Node.js 18+ 后重新打开启动窗口。')
    version = subprocess.check_output([node, '--version'], encoding='utf-8', creationflags=HIDDEN).strip()
    if int(version.lstrip('v').split('.')[0]) < 18:
        raise LaunchError(f'需要 Node.js 18+，当前为 {version}。')
    if not (ROOT / 'miniapp/node_modules/.bin/uni.cmd').is_file():
        raise LaunchError('前端依赖尚未安装，请在 miniapp 目录运行 npm ci。')
    result = subprocess.run([str(python), '-c', 'import fastapi, uvicorn, dotenv'],
                            capture_output=True, creationflags=HIDDEN)
    if result.returncode:
        raise LaunchError('后端依赖不完整，请运行 backend\\.venv\\Scripts\\python.exe -m pip install -r backend/requirements.txt。')
    return python, npm, find_cli(settings.get('wechat_cli'))


def launch() -> None:
    if os.name != 'nt':
        raise LaunchError('此入口用于Windows；macOS/Linux请使用已有scripts/dev-*.sh。')
    LOCAL.mkdir(exist_ok=True)
    with StartupLock(LOCAL / 'startup.lock'):
        print('智游plan：一键启动本地测试环境', flush=True)
        print('1/4 检查工具与服务端口……', flush=True)
        settings = read_json(LOCAL / 'settings.json')
        python, npm, cli = preflight(settings)
        backend_env = backend_environment(settings)
        if settings.get('online_places') is True and backend_env['B_PLANNER_ALLOW_ONLINE'] != '1':
            print('未配置地图服务 Key，本次使用离线草稿；地点等未知资料会标注待核实。', flush=True)
        existing_backend()  # Refuse unknown listeners before doing any build work.
        print('2/4 构建当前本地代码（不拉取远端，不切换分支）……', flush=True)
        # Process variables override machine-specific .env addresses in Vite.
        env = dict(os.environ, VITE_API_BASE_URL=URL, NODE_ENV='production',
                   UNI_OUTPUT_DIR=str(ROOT / 'miniapp/dist/build/mp-weixin'))
        run_logged([npm, 'run', 'build:mp-weixin'], LOCAL / 'build.log', ROOT / 'miniapp', env)
        project = ROOT / 'miniapp/dist/build/mp-weixin'
        if not all((project / name).is_file() for name in ('app.json', 'project.config.json')):
            raise LaunchError(f'构建产物不完整，请查看 {LOCAL / "build.log"}。')
        reuse = refresh_backend_if_needed(backend_env)
        print('3/4 ' + ('复用本项目已运行的测试后端……' if reuse else '启动本项目测试后端……'), flush=True)
        if not reuse:
            initialize_database(python, backend_env)
            start_backend(python, backend_env)
        elif not existing_backend():
            raise LaunchError('原后端在构建期间停止，请再次启动。')
        print('4/4 在微信开发者工具中打开最新构建……', flush=True)
        open_latest(project, cli, LOCAL / 'wechat.log')
        print('\n启动完成。请在新打开的小程序窗口测试。', flush=True)
        print('后端地址：' + URL, flush=True)
        print('测试数据保存在：' + str(DATABASE), flush=True)
        print(('已启用按需在线地点查询；未知资料仍保留待核实提示。' if backend_env['B_PLANNER_ALLOW_ONLINE'] == '1'
               else '当前为本地离线流程测试；缺少资料的必去地点会保留为待核实安排。'), flush=True)
        print('关闭本启动窗口不会停止后端。', flush=True)
        print('下次再次双击本入口即可重建最新版并复用运行中的服务。', flush=True)


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    try:
        launch()
        return 0
    except (LaunchError, RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        print('\n启动未完成：' + str(error), flush=True)
        print('帮助：' + str(ROOT / 'docs/WINDOWS_TEST_START.md'), flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
