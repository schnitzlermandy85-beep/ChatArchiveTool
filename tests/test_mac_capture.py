"""Exercise the capture boundary using a fake process and a 1-pixel PNG."""
import base64
import os
from pathlib import Path
import stat
import subprocess
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import mac_capture


PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
)


class CaptureRegionTest(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.process = Mock(returncode=0)
        self.process.poll.side_effect = lambda: self.process.returncode
        self.paths = []
        self.write = lambda path: path.write_bytes(PNG)
        self.os_info = SimpleNamespace(platform='darwin')
        platform = patch.object(mac_capture, 'sys', self.os_info)
        command = patch.object(mac_capture.subprocess, 'Popen', side_effect=self.fake_picker)
        self.popen = command.start()
        self.addCleanup(command.stop)
        platform.start()
        self.addCleanup(platform.stop)

    def fake_picker(self, args, **kwargs):
        self.assertEqual(args[:-1], ['/usr/sbin/screencapture', '-i', '-s', '-t', 'png'])
        self.assertEqual(kwargs, dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL))
        target = Path(args[-1])
        self.paths.append(target)
        self.assertEqual(target.suffix, '.png')
        self.assertFalse(target.exists())
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(target.parent.stat().st_mode), 0o700)
        self.write(target)
        return self.process

    def tearDown(self):
        for path in self.paths:
            self.assertFalse(path.parent.exists(), 'temporary screenshot directory survived')

    def test_success_and_fresh_directory_per_request(self):
        self.assertEqual(mac_capture.capture_region(self.stop), PNG)
        self.assertEqual(mac_capture.capture_region(self.stop), PNG)
        self.assertEqual(self.popen.call_count, 2)
        self.assertNotEqual(self.paths[0].parent, self.paths[1].parent)
        self.process.terminate.assert_not_called()

    def test_cancel_or_no_file_does_not_retry(self):
        self.write = lambda _: None
        for status in (0, 1):
            self.process.returncode = status
            self.assertIsNone(mac_capture.capture_region(self.stop))
        self.assertEqual(self.popen.call_count, 2)

    def test_unsupported_or_already_stopped(self):
        self.os_info.platform = 'win32'
        with self.assertRaisesRegex(ValueError, 'macOS'):
            mac_capture.capture_region(self.stop)
        self.os_info.platform = 'darwin'
        self.stop.set()
        self.assertIsNone(mac_capture.capture_region(self.stop))
        self.popen.assert_not_called()

    def test_stop_terminates_pending_picker_and_discards_file(self):
        self.process.returncode = None
        self.write = lambda path: (path.write_bytes(PNG), self.stop.set())
        self.assertIsNone(mac_capture.capture_region(self.stop))
        self.process.terminate.assert_called_once()
        self.process.wait.assert_called_once_with(timeout=1)
        self.process.kill.assert_not_called()

    def test_timeout_reaps_unresponsive_picker(self):
        self.process.returncode = None
        self.process.wait.side_effect = [subprocess.TimeoutExpired('picker', 1), -9]
        with patch.object(mac_capture, '_TIMEOUT', 0), self.assertRaisesRegex(ValueError, '超时'):
            mac_capture.capture_region(self.stop)
        self.process.terminate.assert_called_once()
        self.process.kill.assert_called_once()
        self.assertEqual(self.process.wait.call_count, 2)

    def test_failed_exit_and_launch_error_hide_private_paths(self):
        self.process.returncode = 1
        with self.assertRaisesRegex(ValueError, '屏幕录制权限'):
            mac_capture.capture_region(self.stop)
        self.popen.side_effect = PermissionError('/private/secret')
        with self.assertRaises(ValueError) as error:
            mac_capture.capture_region(self.stop)
        self.assertNotIn('secret', str(error.exception))

    def test_import_limits_and_corrupt_image(self):
        with patch.object(mac_capture.screenshot_import, 'MAX_BYTES', len(PNG) - 1):
            with self.assertRaisesRegex(ValueError, '缩小'):
                mac_capture.capture_region(self.stop)
        with patch.object(mac_capture.screenshot_import, 'MAX_PIXELS', 0):
            with self.assertRaisesRegex(ValueError, '像素'):
                mac_capture.capture_region(self.stop)
        for data in (b'', b'not a PNG', PNG[:-18]):
            self.write = lambda path: path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, '不完整'):
                mac_capture.capture_region(self.stop)

    @unittest.skipUnless(os.name == 'posix', 'POSIX file semantics')
    def test_wrong_output_type_is_not_followed(self):
        def substitute(path):
            decoy = path.parent / 'other.png'
            decoy.write_bytes(PNG)
            path.symlink_to(decoy)
        self.write = substitute
        with self.assertRaises(ValueError):
            mac_capture.capture_region(self.stop)
