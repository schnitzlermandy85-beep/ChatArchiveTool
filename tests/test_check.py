"""Exercise the regression launcher without recursively running its suites."""
from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, call, patch

from scripts import check


class CheckTests(unittest.TestCase):
    def test_redirected_output_does_not_depend_on_the_windows_code_page(self):
        result = subprocess.run(
            [sys.executable, str(check.ROOT / "scripts/check.py"), "--help"],
            env={**os.environ, "PYTHONIOENCODING": "ascii"},
            capture_output=True, check=True, encoding="utf-8", timeout=20,
        )
        self.assertIn("附加 Chromium 回归", result.stdout)

    def plan(self, *args):
        steps = []
        url = "http://127.0.0.1:43210/"

        def record(command, env, timeout):
            home = Path(env["HOME"])
            self.assertTrue(home.is_dir())
            self.assertEqual(env["USERPROFILE"], str(home))
            self.assertEqual(Path(env["CHATARCHIVE_DATA_DIR"]), home / "data")
            self.assertEqual(env["PYTHON"], sys.executable)
            for key in ("CHATARCHIVE_SCREENSHOTS", "CHATARCHIVE_LAUNCH_READY", "API_KEY", "NODE_OPTIONS"):
                self.assertNotIn(key, env)
            self.assertGreater(timeout, 0)
            steps.append((command, home))

        with patch.dict(os.environ, CHATARCHIVE_DATA_DIR="/personal", CHATARCHIVE_SCREENSHOTS="/personal",
                        CHATARCHIVE_LAUNCH_READY="private", NODE_OPTIONS="--inspect", API_KEY="private"), \
             patch.object(check.shutil, "which", return_value="node"), \
             patch.object(check, "run", side_effect=record), \
             patch.object(check, "loopback", side_effect=lambda env: nullcontext(url)), \
             redirect_stdout(StringIO()):
            self.assertEqual(check.main(list(args)), 0)
        self.assertEqual(len({home for _, home in steps}), len(steps))
        for _, home in steps:
            self.assertFalse(home.exists())
        return [command for command, _ in steps]

    def test_default_and_optional_groups(self):
        basic = self.plan()
        self.assertEqual(basic, [[sys.executable, "run_tests.py"], ["node", "tests/ui_smoke.cjs"],
                                 ["node", "tests/qq_sessions.cjs"]])
        browser = self.plan("--only-browser")
        self.assertEqual(self.plan("--browser"), basic + browser)
        expected = sorted(path.name for path in (check.ROOT / "tests").glob("*_browser.cjs"))
        self.assertEqual(sorted(Path(command[1]).name for command in browser), expected)
        for command in browser:
            name = Path(command[1]).name
            if name in ("ui_browser.cjs", "export_browser.cjs", "insights_browser.cjs"):
                self.assertEqual(command[2:], ["http://127.0.0.1:43210/"])
            else:
                self.assertEqual(command[2:], [])

    def test_no_silent_skip_when_tool_is_missing_or_group_fails(self):
        errors = StringIO()
        with redirect_stderr(errors), redirect_stdout(StringIO()), patch.object(check.shutil, "which") as node:
            node.return_value = None
            self.assertNotEqual(check.main([]), 0)
            self.assertIn("Node.js", errors.getvalue())
            node.return_value = "node"
            with patch.object(check, "run", side_effect=RuntimeError("synthetic failure")) as run:
                self.assertNotEqual(check.main(["--browser"]), 0)
                run.assert_called_once()
            self.assertIn("run_tests.py", errors.getvalue())
            self.assertIn("synthetic failure", errors.getvalue())

    def test_server_cleanup_on_failed_browser_group(self):
        channel, child, worker = Mock(), Mock(), Mock()
        channel.recv.return_value = 54321
        worker.is_alive.return_value = True
        with patch.object(check.multiprocessing, "get_context") as context:
            context.return_value.Pipe.return_value = channel, child
            context.return_value.Process.return_value = worker
            with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
                with check.loopback({}) as url:
                    self.assertEqual(url, "http://127.0.0.1:54321/")
                    raise RuntimeError("synthetic failure")
        worker.start.assert_called_once()
        channel.close.assert_called_once()
        child.close.assert_called_once()
        worker.kill.assert_called_once()
        worker.close.assert_called_once()

    def test_startup_failure_closes_both_channels_without_joining_unstarted_worker(self):
        parent, child, worker = Mock(), Mock(), Mock(pid=None)
        worker.start.side_effect = OSError("cannot spawn")
        with patch.object(check.multiprocessing, "get_context") as context:
            context.return_value.Pipe.return_value = parent, child
            context.return_value.Process.return_value = worker
            with self.assertRaisesRegex(OSError, "cannot spawn"), check.loopback({}):
                self.fail("Startup must fail before the browser runs")
        parent.close.assert_called_once()
        child.close.assert_called_once()
        worker.join.assert_not_called()
        worker.kill.assert_not_called()
        worker.close.assert_called_once()


@contextmanager
def fake_suite(platform):
    """Mock the OS boundary, including symbols absent on the host platform."""
    process = Mock(pid=4567)
    process.poll.return_value = None
    with patch.object(check.os, "name", platform), \
         patch.object(check.os, "killpg", create=True) as killpg, \
         patch.object(check.signal, "SIGKILL", 9, create=True), \
         patch.object(subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True), \
         patch.object(subprocess, "run") as taskkill, patch.object(subprocess, "Popen") as launch:
        launch.return_value.__enter__.return_value = process
        yield process, launch, killpg, taskkill


class ProcessCleanupTests(unittest.TestCase):
    def test_completed_suite_never_signals_the_old_pid(self):
        for platform in ("posix", "nt"):
            for code in (0, 1):
                with self.subTest(platform=platform, code=code), fake_suite(platform) as suite:
                    process, _, killpg, taskkill = suite
                    process.wait.return_value = code
                    with self.assertRaisesRegex(RuntimeError, "退出码 1") if code else nullcontext():
                        check.run(["node"], {}, 1)
                    process.poll.assert_not_called()
                    process.kill.assert_not_called()
                    killpg.assert_not_called()
                    taskkill.assert_not_called()

    def test_posix_timeout_kills_group_and_reaps_child(self):
        with fake_suite("posix") as (process, launch, killpg, taskkill):
            timeout = subprocess.TimeoutExpired(["node"], 1)
            process.wait.side_effect = [timeout, -9]
            with self.assertRaises(subprocess.TimeoutExpired) as caught:
                check.run(["node"], {}, 1)
            self.assertIs(caught.exception, timeout)
            self.assertTrue(launch.call_args.kwargs["start_new_session"])
            killpg.assert_called_once_with(4567, 9)
            self.assertEqual(process.wait.call_args_list, [call(timeout=1), call(timeout=5)])
            taskkill.assert_not_called()

    def test_windows_interrupt_kills_tree_and_reraises(self):
        with fake_suite("nt") as (process, launch, killpg, taskkill):
            process.wait.side_effect = [KeyboardInterrupt(), 1]
            with self.assertRaises(KeyboardInterrupt):
                check.run(["node"], {}, 1)
            self.assertEqual(launch.call_args.kwargs["creationflags"], 512)
            taskkill.assert_called_once_with(["taskkill", "/T", "/F", "/PID", "4567"],
                                             env={}, check=True, timeout=15)
            process.wait.assert_called_with(timeout=5)
            killpg.assert_not_called()

    def test_windows_cleanup_error_preserves_original_timeout(self):
        for failure in (OSError("missing"), subprocess.CalledProcessError(1, "taskkill"),
                        subprocess.TimeoutExpired("taskkill", 15)):
            with self.subTest(failure=failure), fake_suite("nt") as (process, _, _, taskkill):
                taskkill.side_effect = failure
                timeout = subprocess.TimeoutExpired("node", 1)
                process.wait.side_effect = [timeout, 1]
                with self.assertRaises(subprocess.TimeoutExpired) as caught, redirect_stderr(StringIO()):
                    check.run(["node"], {}, 1)
                self.assertIs(caught.exception, timeout)
                process.kill.assert_called_once()
                process.wait.assert_called_with()

    def test_already_exited_or_racing_child_is_left_alone(self):
        for polls in ([0], [None, 0]):
            with self.subTest(polls=polls), fake_suite("posix") as (process, _, killpg, _):
                process.wait.side_effect = KeyboardInterrupt()
                process.poll.side_effect = polls
                killpg.side_effect = ProcessLookupError()
                with self.assertRaises(KeyboardInterrupt):
                    check.run(["node"], {}, 1)
                self.assertEqual(killpg.call_count, len(polls) - 1)
                process.kill.assert_not_called()
