"""Explicit JSON actions for the desktop UI. Authentication and I/O live in web_http."""

from __future__ import annotations

import json
import os
import subprocess
import urllib.parse
import webbrowser

from core import QCE, child_command
import desktop_exporters
import native_share
from platform_support import open_folder
from report_flow import ExportReport
import screenshot_import


class UnknownRoute(Exception):
    """The requested path is not an exposed desktop action."""


def _history(controller, action, payload):
    history = controller.history
    fields = set(payload)
    if action == 'compare' and fields in ({'id'}, {'id', 'otherId'}):
        return history.compare(payload['id'], payload.get('otherId'))
    if action == 'forget' and fields == {'id'}:
        with controller.lock:
            history.forget(payload['id'])
            if controller.state.get('analysisHistoryId') == payload['id']:
                controller.state['analysisHistoryId'] = ''
    elif action == 'alias' and fields == {'id', 'alias'}:
        history.rename(payload['id'], payload['alias'])
    elif action == 'clear' and not fields:
        with controller.lock:
            history.clear()
            controller.state['analysisHistoryId'] = ''
    else:
        raise ValueError('无效的报告历史操作')
    return {'entries': history.entries()}


def _browse(payload):
    kind = payload.get('kind')
    category = payload.get('category', 'messages')
    if kind not in ('folder', 'file') or category not in ('messages', 'zip', 'model', 'output', 'db'):
        raise ValueError('选择器类型不正确')
    result = subprocess.run(
        child_command('filepicker', kind, category),
        capture_output=True,
        text=True,
        encoding='utf-8',
        env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        timeout=300,
    )
    if result.returncode:
        raise ValueError('文件选择器未能打开，请在输入框中填写路径')
    return {'path': json.loads(result.stdout)}


def _open_qce(controller, payload):
    client = QCE(payload.get('address') or 'http://127.0.0.1:40653')
    token = payload.get('token') or desktop_exporters.refresh_qce_token() or controller.token
    suffix = '?token=' + urllib.parse.quote(token, safe='') if token else ''
    webbrowser.open(client.base + '/qce/auth' + suffix)


def _screenshots(controller, action, payload):
    if action == 'capture':
        if set(payload) != {'generation'} or not screenshot_import.capability():
            raise ValueError('请使用包含截图识别的 Mac 桌面包，或选择已有截图。')
        from mac_capture import capture_region

        with controller.local_io('capture'):
            return controller.screenshots.capture(payload, capture_region, controller.stop)
    if action not in ('reset', 'upload', 'export'):
        raise UnknownRoute()
    options = payload.copy()
    exporting = action == 'export'
    flow = ExportReport.from_payload(options.pop('reportFlow', None), 'screenshots') if exporting else None
    with controller.lock:
        if controller.state['busy']:
            raise ValueError('请等待当前任务完成后再操作截图')
        controller.stop.clear()
        controller.state.update(
            busy=True, operation='screenshots', status='running', stage='正在本机处理截图', progress=None
        )
    try:
        if exporting:
            target, summary = controller.screenshots.export(options)
            with controller.lock:
                controller.flow = flow
                controller.select_archive(target)
                controller.state.update(
                    summary=summary,
                    messageCount=summary['messageCount'],
                    voiceCount=0,
                    progress=100,
                    status='complete',
                    stage='截图档案已保存。仅包含已核对的截图内容。',
                )
            if flow:
                flow.run(controller, target, summary)
            return {'path': str(target), 'summary': summary}
        result = (
            controller.screenshots.reset() if action == 'reset' else controller.screenshots.upload(options)
        )
        with controller.lock:
            controller.state.update(status='ready', stage='截图识别完成，请在截图页面核对。')
        return result
    except Exception:
        with controller.lock:
            controller.state.update(status='error', stage='截图处理未完成，请查看截图页面提示。')
        raise
    finally:
        with controller.lock:
            controller.state['busy'] = False


def dispatch(controller, path, payload):
    """Dispatch an authenticated JSON object. Never derive callables from client input."""
    if not path.startswith('/api/'):
        raise UnknownRoute()
    route = path[5:]
    if route.startswith(('sessions/', 'pending/')):
        return controller.workspace.handle(controller, route, payload)
    if route.startswith('history/'):
        return _history(controller, route.removeprefix('history/'), payload)
    if route.startswith('screenshots/'):
        return _screenshots(controller, route.removeprefix('screenshots/'), payload)
    match route:
        case 'intake/inspect':
            if (
                set(payload) - {'path', 'sourceReview'}
                or 'path' not in payload
                or not isinstance(payload['path'], str)
                or not payload['path'].strip()
            ):
                raise ValueError('请选择聊天文件或文件夹')
            with controller.local_io('intake'):
                review = controller.workspace.source_review(payload, 'path') if 'sourceReview' in payload else None
                result = controller.intake.inspect(payload['path'])
                if review:
                    review()
                return result
        case 'analysis/evidence':
            return controller.read_evidence(payload)
        case 'wechat/participants':
            return controller.wechat_participants(payload)
        case 'archive/save-text':
            return controller.save_text(payload)
        case 'analysis/inspect':
            return controller.inspect_analysis(payload)
        case 'analysis/prepare':
            return controller.prepare_analysis(payload)
        case 'wechat-share':
            return {'message': native_share.enable_share()}
        case 'browse':
            return _browse(payload)
        case 'connect':
            controller.connect(payload)
        case 'start':
            controller.start(payload)
        case 'report-flow/resume':
            controller.resume_report(payload)
        case 'analysis/start':
            controller.start_analysis(payload)
        case 'stop':
            controller.cancel()
        case 'install':
            controller.install()
        case 'component':
            controller.component_action(payload.get('action'), payload)
        case 'qce-ui':
            _open_qce(controller, payload)
        case 'setup':
            desktop_exporters.open_setup(payload.get('action'))
        case 'wechat-cancel':
            desktop_exporters.cancel_wechat()
        case 'analysis/open-folder':
            if controller.analysis_last is None:
                raise ValueError('请先生成关系报告')
            open_folder(controller.analysis_last)
        case 'open-folder':
            if controller.last is None:
                raise ValueError('还没有完成的档案')
            open_folder(controller.last)
        case _:
            raise UnknownRoute()
    return {'ok': True}
