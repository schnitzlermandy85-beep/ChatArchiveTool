"""Exercise desktop actions without a web server, OS dialogs or chat clients."""
from contextlib import nullcontext
from pathlib import Path
from threading import RLock
import unittest
from unittest.mock import Mock, patch

from web_actions import UnknownRoute, dispatch


class DesktopActionTests(unittest.TestCase):
    def setUp(self):
        self.controller = Mock(state={'busy': False}, lock=RLock())
        self.controller.local_io.side_effect = lambda kind: nullcontext()

    def test_unknown_actions_cannot_start_a_job_or_modify_state(self):
        for route in ('start', '/start', '/api/start/', '/api/shutdown', '/api/screenshots/unlisted',
                      '/api/screenshots/extra/export', '/api/__class__'):
            with self.subTest(route=route), self.assertRaises(UnknownRoute):
                dispatch(self.controller, route, {})
        self.assertEqual(self.controller.state, {'busy': False})
        self.assertEqual(self.controller.mock_calls, [])

    def test_launch_acknowledgement_and_plain_results_remain_distinct(self):
        payload = {'example': 1}
        self.assertEqual(dispatch(self.controller, '/api/start', payload), {'ok': True})
        self.controller.start.assert_called_once_with(payload)
        self.controller.prepare_analysis.return_value = {'previewId': 'preview'}
        self.assertEqual(dispatch(self.controller, '/api/analysis/prepare', payload), {'previewId': 'preview'})
        dispatch(self.controller, '/api/pending/restore', payload)
        self.controller.workspace.handle.assert_called_once_with(self.controller, 'pending/restore', payload)

    def test_file_picker_and_inspect_validate_before_io(self):
        with patch('web_actions.subprocess.run') as launch:
            for payload in ({}, {'kind': 'program'}, {'kind': 'folder', 'category': 'other'}):
                with self.assertRaisesRegex(ValueError, '选择器'):
                    dispatch(self.controller, '/api/browse', payload)
            launch.assert_not_called()
            launch.return_value = Mock(returncode=0, stdout='""')
            self.assertEqual(dispatch(self.controller, '/api/browse', {'kind': 'file'}), {'path': ''})
            self.assertEqual(launch.call_args.kwargs['timeout'], 300)
        for payload in ({'path': '  '}, {'path': 22}, {'path': 'p', 'output': 'q'}):
            with self.assertRaisesRegex(ValueError, '聊天文件'):
                dispatch(self.controller, '/api/intake/inspect', payload)
        self.controller.local_io.assert_not_called()
        dispatch(self.controller, '/api/intake/inspect', {'path': 'p'})
        self.controller.local_io.assert_called_once_with('intake')
        self.controller.intake.inspect.assert_called_once_with('p')

    def test_history_actions_must_match_exact_payload(self):
        for action, payload in [('clear', {'id': 'x'}), ('compare', {}), ('forget', {'id': 'x', 'force': True}),
                                ('alias', {'id': 'x'}), ('unknown', {})]:
            with self.assertRaisesRegex(ValueError, '历史操作'):
                dispatch(self.controller, '/api/history/' + action, payload)
        self.assertEqual(self.controller.history.mock_calls, [])
        self.controller.state['analysisHistoryId'] = 'current'
        dispatch(self.controller, '/api/history/forget', {'id': 'old'})
        self.assertEqual(self.controller.state['analysisHistoryId'], 'current')
        dispatch(self.controller, '/api/history/clear', {})
        self.assertEqual(self.controller.state['analysisHistoryId'], '')

    def test_failed_screenshot_upload_releases_busy_flag_without_claiming_an_archive(self):
        self.controller.state['busy'] = True
        with self.assertRaisesRegex(ValueError, '请等待'):
            dispatch(self.controller, '/api/screenshots/reset', {})
        self.controller.screenshots.reset.assert_not_called()
        self.assertEqual(self.controller.state, {'busy': True})
        self.controller.state['busy'] = False
        self.controller.screenshots.upload.side_effect = ValueError('synthetic')
        with self.assertRaisesRegex(ValueError, 'synthetic'):
            dispatch(self.controller, '/api/screenshots/upload', {'data': 'example'})
        self.assertFalse(self.controller.state['busy'])
        self.assertEqual(self.controller.state['status'], 'error')
        self.controller.select_archive.assert_not_called()

    def test_screenshot_export_separates_plan_from_reviewed_data(self):
        target, summary = Path('example'), {'messageCount': 3}
        self.controller.screenshots.export.return_value = (target, summary)
        options = {'reviewed': True, 'reportFlow': {'mode': 'local'}}
        with patch('web_actions.ExportReport.from_payload') as plan:
            result = dispatch(self.controller, '/api/screenshots/export', options)
        self.assertEqual(result, {'path': str(target), 'summary': summary})
        self.assertEqual(options['reportFlow'], {'mode': 'local'})
        self.controller.screenshots.export.assert_called_once_with({'reviewed': True})
        self.controller.select_archive.assert_called_once_with(target)
        plan.assert_called_once_with(options['reportFlow'], 'screenshots')
        plan.return_value.run.assert_called_once_with(self.controller, target, summary)
        self.assertFalse(self.controller.state['busy'])
