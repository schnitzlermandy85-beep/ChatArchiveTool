"""Run local regression tests from any directory, without installing tools.

python scripts/check.py                 Python + two dependency-free Node checks
python scripts/check.py --browser       also run six headless Chromium checks
python scripts/check.py --only-browser  only run the six Chromium checks
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext
import multiprocessing
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading


ROOT = Path(__file__).resolve().parents[1]
BASIC = ("run_tests.py", "tests/ui_smoke.cjs", "tests/qq_sessions.cjs")
# These three consume a URL. Evidence needs no server. Sessions and QQ launch
# their own synthetic Python fixtures and read PYTHON from the environment.
HOSTED = ("ui", "export", "insights")
BROWSERS = tuple(f"tests/{name}_browser.cjs" for name in (*HOSTED, "evidence", "sessions", "qq_service"))


def environment(home):
    """Pass through tool locations, never app state, login tokens or launch flags."""
    keep = ("PATH", "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "PROGRAMFILES",
            "LANG", "LC_ALL", "LC_CTYPE", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
            "NODE_PATH", "PLAYWRIGHT_BROWSERS_PATH", "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
    env = {k: os.environ[k] for k in keep if os.environ.get(k)}
    # Playwright normally derives the installed browser cache from HOME. Retain
    # that one tool location without reusing the user's browser profile.
    if "PLAYWRIGHT_BROWSERS_PATH" not in env:
        if sys.platform == "darwin":
            cache = Path.home() / "Library/Caches"
        elif os.name == "nt":
            cache = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        else:
            cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(cache / "ms-playwright")
    for key in ("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP", "APPDATA", "LOCALAPPDATA"):
        env[key] = str(home)
    env.update(CHATARCHIVE_DATA_DIR=str(home / "data"), PYTHON=sys.executable,
               PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONNOUSERSITE="1",
               NO_PROXY="127.0.0.1,localhost")
    return env


def _serve(channel, env):
    """Separate, disposable app process. No desktop launcher or OS integration."""
    os.environ.clear()
    os.environ.update(env)
    tempfile.tempdir = None
    sys.path.insert(0, str(ROOT))
    import web_app

    def guard(event, args):
        if event == "socket.bind" and args[1][0] != "127.0.0.1":
            raise RuntimeError("测试服务只能绑定 127.0.0.1")
        if event in {"socket.connect", "subprocess.Popen", "os.system", "os.startfile",
                     "os.exec", "os.posix_spawn", "webbrowser.open"}:
            raise RuntimeError(f"测试服务禁止外部操作 {event}")

    sys.addaudithook(guard)
    web_app.mac_sessions.available = web_app.screenshot_import.capability = lambda: False
    web_app.voice_available = web_app.wechat_supported = lambda: False
    web_app.desktop_exporters.status = lambda: dict(desktopOS="darwin", wechatMac=True, qceInstallSupported=False)
    with channel, web_app.make_server(port=0) as server:
        worker = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            channel.send(server.server_port)
            channel.recv()
        except EOFError:
            pass
        finally:
            server.controller.stop.set()
            server.shutdown()
            worker.join()


@contextmanager
def loopback(env):
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    app = ctx.Process(target=_serve, args=(child, env), daemon=True)
    try:
        try:
            app.start()
        finally:
            child.close()
        if not parent.poll(20):
            raise RuntimeError("本机测试服务启动超时，请检查回环端口权限。")
        try:
            port = parent.recv()
        except EOFError:
            raise RuntimeError("本机测试服务启动失败，请检查上方的 Python 错误。") from None
        yield f"http://127.0.0.1:{port}/"
    finally:
        parent.close()
        if app.pid is not None:
            app.join(3)
            if app.is_alive():
                app.kill()
                app.join()
        app.close()


def _stop_tree(process, env):
    """Interrupt a running suite and its fixtures, never a recycled PID."""
    if process.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                           env=env, check=True, timeout=15)
        process.wait(timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        # A test may exit in the race between poll and tree termination.
        if process.poll() is None:
            print(f"清理测试进程组失败，改为终止主进程。请检查残留的测试进程。{exc}", file=sys.stderr)
            process.kill()
            process.wait()


def run(command, env, timeout):
    # Isolate Ctrl+C so the runner can clean up the whole tree while the
    # leader is still alive. Popen's context manager reaps the direct child.
    with subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                          start_new_session=os.name == "posix",
                          creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0) as process:
        try:
            code = process.wait(timeout=timeout)
        except BaseException:
            _stop_tree(process, env)
            raise
        if code:
            raise RuntimeError(f"程序退出码 {code}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--browser", action="store_true", help="附加 Chromium 回归")
    mode.add_argument("--only-browser", action="store_true", help="只运行 Chromium 回归")
    args = parser.parse_args(argv)
    suites = () if args.only_browser else BASIC
    if args.browser or args.only_browser:
        suites += BROWSERS
    node = shutil.which("node")
    if not node:
        print("未找到 Node.js，请检查 PATH。未执行回归。", file=sys.stderr)
        return 1
    for index, script in enumerate(suites, 1):
        print(f"\n[{index}/{len(suites)}] {script}", flush=True)
        python = script.endswith(".py")
        try:
            if not (ROOT / script).is_file():
                raise RuntimeError(f"缺少脚本 {script}")
            with tempfile.TemporaryDirectory(prefix="chatarchive-check-") as directory:
                env = environment(Path(directory).resolve())
                command = [sys.executable if python else node, script]
                hosted = Path(script).stem.removesuffix("_browser") in HOSTED
                with (loopback(env) if hosted else nullcontext()) as url:
                    if url:
                        command.append(url)
                    run(command, env, 600 if python else 180)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            print(f"失败 {script} — {exc}", file=sys.stderr)
            if python or script.endswith("sessions_browser.cjs"):
                print(f"请核对 {sys.executable} 和 requirements-dev.txt 中的测试依赖。", file=sys.stderr)
            if script in BROWSERS:
                print("请检查 Playwright 和 Chromium，必要时指定 NODE_PATH 与 "
                      "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH。", file=sys.stderr)
            return 1
    print(f"\n已通过 {len(suites)} 组回归。" + ("" if args.only_browser else "Python 平台限定项以 unittest 输出为准。"))
    return 0


if __name__ == "__main__":
    # Redirected Windows consoles may use a legacy code page. A Chinese
    # summary must not mask the original failure or turn a pass into an error.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
