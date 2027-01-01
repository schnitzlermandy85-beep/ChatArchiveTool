"""End-to-end verification of the packaged executable, with isolated synthetic data."""
import base64
import io
import json
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from web_assets import parse_web_assets, read_web_assets


def check_packaged_assets(url, page):
    token = re.search(r'name="archive-token" content="([A-Za-z0-9_-]+)"', page)
    expected_page = (ROOT / 'web/index.html').read_text(encoding='utf-8')
    assert token and page.replace(token[1], '__ARCHIVE_TOKEN__') == expected_page, 'Packaged entry page mismatch'
    assets = parse_web_assets(page)
    assert assets == read_web_assets(ROOT), 'Packaged web/index.html uses a different asset list'
    for name in assets:
        with urllib.request.urlopen(url + name, timeout=5) as response:
            data = response.read()
            expected = (ROOT / 'web' / name).read_bytes()
            assert response.status == 200 and data and data == expected, f'Packaged asset mismatch for web/{name}'


def main():
    executable = str(Path(sys.argv[1]).resolve())
    if sys.platform == 'darwin' and '--skip-native-launcher-check' not in sys.argv:
        from smoke_mac_launcher import check
        check(executable)
    with tempfile.TemporaryDirectory(prefix='chatarchive-package-') as temp:
        root = Path(temp).resolve()
        env = {**os.environ, 'CHATARCHIVE_DATA_DIR': str(root / 'data')}
        subprocess.run([executable, '--check'], env=env, check=True, timeout=30)
        assert 'Startup check passed' in (root / 'data/logs/startup.log').read_text(encoding='utf-8')
        # Unknown helpers must exit, never launch a second server.
        invalid = subprocess.run([executable, '--helper', 'invalid'], env=env, timeout=30)
        assert invalid.returncode == 2
        if sys.platform == 'darwin' and platform.machine().lower() == 'arm64':
            job = root / 'cancelled-connection'; job.mkdir()
            (job / 'cancel').touch()
            (job / 'request.json').write_text('{}')
            cancelled = subprocess.run([executable, '--helper', 'wechat_connect', str(job / 'request.json')], env=env, timeout=15)
            assert cancelled.returncode == 2
            assert not (job / 'status.json').exists()  # Retired helper never starts a reader.
        source = root / '示例 聊天'
        shutil.copytree(Path(__file__).resolve().parents[1] / 'examples/synthetic-chat', source)
        process = subprocess.Popen([executable, '--no-browser'], env=env)
        try:
            url_file = root / 'data/logs/current-url.txt'
            deadline = time.monotonic() + 30
            while not url_file.exists():
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError('Packaged server did not start')
                time.sleep(.1)
            url = url_file.read_text(encoding='utf-8').strip()
            with urllib.request.urlopen(url, timeout=5) as response:
                page = response.read().decode('utf-8')
            token = re.search(r'name="archive-token" content="([^"]+)"', page).group(1)

            def api(route, body=None, timeout=10):
                request = urllib.request.Request(url + 'api/' + route,
                    data=json.dumps(body).encode() if body is not None else None,
                    headers={'X-Archive-Token': token, 'Content-Type': 'application/json'})
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return json.load(response)

            config = api('config')
            assert Path(config['demoArchive']).is_file()
            assert config['onboardingSeen'] is False
            assert 'id="onboarding"' in page and 'id="tour-demo"' in page
            assert api('onboarding/finish', {})['ok'] and api('config')['onboardingSeen']
            check_packaged_assets(url, page)
            assert config['output'] == str(root / 'data/exports')
            assert config['appVersion'] == (Path(__file__).resolve().parents[1] / 'VERSION').read_text().strip()
            if sys.platform == 'darwin':
                assert config['wechatNative'] and config['wechatShareBundled']
                assert not config['wechatSupported'] and not config['wechatReady']
            if sys.platform == 'darwin':
                assert config['wechatOfficialGuide'] is True
                assert config['wechatMac'] is True
                assert config['wechatInstalled'] is False
                assert not list(Path(executable).parent.parent.rglob('wechat_keys'))
                assert config['qceInstalled'] is False
            # Call OCR through the frozen app, never through the source-tree helper.
            assert config['screenshotAvailable'] == (sys.platform == 'darwin')
            assert config['macSessions'] == (sys.platform == 'darwin')
            if sys.platform == 'darwin':
                sessions = Path(executable).parent.parent / 'Frameworks/mac-sessions'
                assert sessions.is_file() and os.access(sessions, os.X_OK)
                subprocess.run(['lipo', str(sessions), '-verify_arch', platform.machine()], check=True)
                subprocess.run(['codesign','--verify','--strict',str(sessions)],check=True)
                from PIL import Image, ImageDraw, ImageFont
                helper = Path(executable).parent.parent / 'Frameworks/screenshot-ocr'
                assert helper.is_file() and os.access(helper, os.X_OK), helper
                subprocess.run(['lipo', str(helper), '-verify_arch', platform.machine()], check=True)
                subprocess.run(['codesign', '--verify', '--strict', str(helper)], check=True)
                fixture = Image.new('RGB', (1000, 300), 'white')
                font = ImageFont.truetype('/System/Library/Fonts/Helvetica.ttc', 48)
                ImageDraw.Draw(fixture).text((60, 100), 'Hello archive 123', font=font, fill='black')
                stream = io.BytesIO()
                fixture.save(stream, format='PNG')
                generation = api('screenshots/reset', {})['generation']
                upload = api('screenshots/upload', {
                    'generation': generation,
                    'data': base64.b64encode(stream.getvalue()).decode('ascii'),
                }, timeout=120)
                assert any('Hello archive 123' in row['text'] for row in upload['rows']), upload
                row = next(row for row in upload['rows'] if 'Hello archive 123' in row['text'])
                exported = api('screenshots/export', {
                    'generation': generation, 'reviewed': True,
                    'output': str(root / 'screenshot-result'), 'order': [upload['id']],
                    'rows': [{**row, 'image': upload['id'], 'sender': 'self',
                              'kind': 'text', 'time': '2026-10-12T10:00:00+08:00'}],
                })
                archive = Path(exported['path'])
                record = json.loads((archive / 'messages.jsonl').read_text(encoding='utf-8'))
                assert record['text'] == row['text']
                assert record['sender']['isSelf'] is True and record['timestamp'] is not None
                assert (archive / record['original']['path']).read_bytes() == stream.getvalue()
                assert exported['summary']['historyCompleteness'] == 'screenshots_only'
                print('PASS: bundled OCR architecture, signature, real Vision recognition and reviewed export')
            assert 'id="help-view"' in page and 'id="help-search"' in page
            assert '会暂时退出微信' not in page
            assert 'data-component="install-qq"' in page
            assert 'data-component="init-wechat"' not in page
            assert 'id="wechat-official-guide"' in page
            inspection = api('analysis/inspect', {'archive': str(source)})
            preview = api('analysis/prepare', {'archive': str(source),
                'selfId': inspection['participants'][0]['id'], 'relationship': 'friend', 'mode': 'local'})
            assert 'sample' not in preview['preview'] and not preview['preview']['canUseAI']
            api('analysis/start', {'previewId': preview['previewId'], 'mode': 'local'})
            deadline = time.monotonic() + 20
            while True:
                state = api('state')
                if not state['busy']:
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError('Packaged analysis timed out')
                time.sleep(.1)
            assert state['analysisResult'], state
            request = urllib.request.Request(url + 'analysis/report.html', headers={'Cookie': 'archive_session=' + token})
            with urllib.request.urlopen(request, timeout=5) as response:
                content = response.read().decode('utf-8')
                assert 'figure-4' in content and '逐月情感表达' in content and '@page' in content
                assert 'id="method-svg"' in content and 'paperbanana-method.txt' in content
                assert 'function readMethodPNG' in content and 'report-illustrated.html' in content
                assert sum(state['analysisSummary']['sentiment'].values()) == 1724
            assert state['evidenceAvailable']
            assert api('analysis/evidence', {'id':state['evidenceId']})['groups']
            # Exercise native import inside the frozen executable, including dynamic imports.
            import zipfile
            native = root / '微信合成测试.zip'
            with zipfile.ZipFile(native, 'w') as archive:
                archive.writestr('聊天记录.txt', '·测试甲\n2026年10月8日 10:00\n测试文字\n\n·测试乙\n2026年10月8日 10:01\n[图片] test.png\n')
                archive.writestr('media/test.png', b'synthetic-image')
            assert api('intake/inspect', {'path':str(native)})['kind'] == 'wechat-native'
            api('start', {'platform': 'WeChat', 'mode': 'import', 'source': str(native),
                          'output': str(root / 'native-result'), 'transcribe': False})
            deadline = time.monotonic() + 20
            while True:
                state = api('state')
                if not state['busy']: break
                if time.monotonic() > deadline: raise RuntimeError('Packaged native import timed out')
                time.sleep(.1)
            assert state['status'] == 'complete', state
            assert state['summary']['messageCount'] == 2
            assert state['summary']['media']['image'] == 1
            assert not state['summary']['media'].get('missing_image')
            assert state['summary']['historyCompleteness'] == 'selected_messages_only'
            assert state['summary']['analysisEligible'] is False
            preview = api('wechat/participants', {'source': str(native)})
            assert preview['canConfirm'] and preview['messageCount'] == 2
            api('start', {'platform': 'WeChat', 'mode': 'import', 'source': str(native),
                          'reportFlow': {'mode': 'local', 'relationship': 'colleague'},
                          'confirmedSelf': {'name': '测试甲', 'privateChat': True, 'fingerprint': preview['fingerprint']},
                          'output': str(root / 'native-result'), 'transcribe': False})
            deadline = time.monotonic() + 20
            while (state := api('state'))['busy']:
                if time.monotonic() > deadline: raise RuntimeError('Confirmed import timed out')
                time.sleep(.1)
            assert state['status'] == 'complete' and state['summary']['analysisEligible'], state
            assert state['reportFlow']['phase'] == 'complete' and state['analysisResult'], state
            assert state['analysisSummary']['relationshipLabel'] == '同事'
            saved = state['analysisArchive']
            for fmt in ('txt', 'csv'):
                result = api('archive/save-text', {'archive': saved, 'format': fmt})
                assert result['count'] == 2 and '测试文字' in (Path(saved) / result['filename']).read_text(encoding='utf-8-sig')
            folder = root / '可选会话'
            folder.mkdir()
            qq = folder / 'QQ.json'
            qq.write_text(json.dumps({'chatInfo': {'type': 'private'}, 'messages': [
                {'id': i, 'timestamp': 1790820000 + i, 'sender': {'uid': str(i), 'name': name},
                 'content': {'elements': [{'type': 'text', 'data': {'text': '你好'}}]}}
                for i, name in enumerate(('小甲', '小乙'), 1)
            ]}), encoding='utf-8')
            row, = api('sessions/folder', {'path':str(folder)})['sessions']
            assert row['platform']=='QQ' and api('sessions/resolve', {'id':row['id']})['path']==str(qq)
            api('sessions/clear', {})
            api('start', {'platform': 'QQ', 'mode': 'import', 'source': str(qq),
                          'reportFlow': {'mode': 'local', 'relationship': 'mentor', 'selfRole': 'teacher', 'includeGroups': True},
                          'output': str(root / 'qq-result'), 'transcribe': False})
            deadline = time.monotonic() + 20
            while (state := api('state'))['busy']:
                if time.monotonic() > deadline: raise RuntimeError('QQ import timed out')
                time.sleep(.1)
            assert state['status'] == 'complete' and state['summary']['mediaProvided'] is False, state
            assert len(api('analysis/inspect', {'archive': state['analysisArchive']})['participants']) == 2
            assert state['reportFlow']['phase'] == 'identity' and not state['analysisResult'], state
            task = api('pending/save', {'id':state['reportFlow']['id']})['pending']
            assert api('pending')['pending'] == task
            api('pending/restore', {'id': task['id']})
            state = api('state')
            api('report-flow/resume', {'id': state['reportFlow']['id'], 'index': 1})
            deadline = time.monotonic() + 20
            while (state := api('state'))['busy']:
                if time.monotonic() > deadline: raise RuntimeError('QQ analysis timed out')
                time.sleep(.1)
            assert state['reportFlow']['phase'] == 'complete' and state['analysisResult'], state
            assert api('pending')['pending'] is None
            assert state['analysisSummary']['relationshipLabel'] == '师生'
            assert state['analysisSummary']['selfRoleLabel'] == '教师'
            group = json.loads(qq.read_text(encoding='utf-8'))
            group['chatInfo'] = {'chatType': 2}
            group['messages'][1]['content']['elements'].append({
                'type':'reply', 'data':{'referencedMessageId':1, 'senderUid':'1'}})
            qq.write_text(json.dumps(group), encoding='utf-8')
            api('start', {'platform':'QQ','mode':'import','source':str(qq),
                          'reportFlow':{'mode':'local','relationship':'friend','includeGroups':True},
                          'output':str(root/'group-result'),'transcribe':False})
            deadline = time.monotonic() + 20
            while (state := api('state'))['busy']:
                if time.monotonic() > deadline: raise RuntimeError('Group report timed out')
                time.sleep(.1)
            assert state['analysisResult'] and not state['evidenceAvailable'], state
            assert state['analysisSummary']['replyCount'] == 1, state
            entries = api('history')['entries']
            group_id = next(item['id'] for item in entries if item['label'] == '群聊')
            private_id = next(item['id'] for item in entries if '教师' in item['label'])
            assert state['analysisHistoryId'] == group_id
            assert api('state')['snapshotRevision'] > state['snapshotRevision']
            assert any(e.get('alias')=='回顾' for e in api('history/alias', {'id':group_id,'alias':'回顾'})['entries'])
            compared = api('history/compare', {'id':group_id,'otherId':private_id})
            assert len(compared['series']) == 2 and compared['series'][0]['monthly'][0]['messageCount'] == 2
            print('PASS: WeChat automatic report, TXT/CSV, QQ identity resumption, self roles, local evidence, groups and history')
            api('shutdown', {})
            assert process.wait(timeout=10) == 0
            print('PASS: packaged startup, assets, platform config, synthetic chat analysis, report, native WeChat ZIP import, shutdown')
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


if __name__ == '__main__':
    main()
