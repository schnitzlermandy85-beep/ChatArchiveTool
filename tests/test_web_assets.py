"""The entry page is the public allowlist for source and packaged launches."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from test_core import test_directory
from test_onboarding import running_server
from scripts.smoke_packaged import check_packaged_assets
import web_app
from web_assets import REPORT_ASSETS, check_web_assets, parse_web_assets, read_web_assets


ROOT = Path(__file__).resolve().parents[1]


class WebAssetTests(unittest.TestCase):
    def test_only_explicit_script_and_stylesheet_urls_in_document_order(self):
        page = """
            <!-- <script src="/obsolete.js"></script> -->
            <link rel="icon" href="/icon.svg">
            <link rel="preload" as="script" href="/first.js">
            <script defer src='/first.js'></script>
            <LINK href="/new-panel.css" REL="StyleSheet" />
            <script src="/extra_tools.min.js"></script>
        """
        self.assertEqual(parse_web_assets(page), ('first.js', 'new-panel.css', 'extra_tools.min.js'))

    def test_invalid_urls_and_duplicates_fail_with_the_entry_page_in_diagnostics(self):
        urls = ('', 'relative.js', '//host/file.js', 'https://host/file.js', '/folder/file.js',
                '/..\\file.js', '/../file.js', '/%2e%2e%2ffile.js', '/file.js?v=1', '/file.js#x',
                '/file.css', '/file.js.bak', '/.hidden.js')
        bad_tags = [f'<script src="{url}"></script>' for url in urls] + [
            '<script src></script>', '<link rel="stylesheet">', '<link rel="stylesheet" href="/file.js">',
            '<script src="/a.js" src="/b.js"></script>',
            '<script src="/one.js"></script><script src="/one.js"></script>',
            '<link rel="stylesheet" href="/ONE.css"><link rel="stylesheet" href="/one.css">',
        ]
        for tag in bad_tags:
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, 'web/index.html'):
                parse_web_assets('<script src="/valid.js"></script>' + tag)
        with self.assertRaisesRegex(ValueError, 'web/index.html'):
            parse_web_assets('<html></html>')

    def test_report_dependencies_cannot_become_public_through_the_entry_page(self):
        for name in REPORT_ASSETS:
            tag = (f'<script src="/{name}"></script>' if name.endswith('.js')
                   else f'<link rel="stylesheet" href="/{name}">')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Report-only'):
                parse_web_assets(tag)

    def test_new_assets_are_checked_alongside_the_private_report_files(self):
        with test_directory() as folder:
            root = Path(folder)
            web = root / 'web'
            web.mkdir()
            (web / 'index.html').write_text(
                '<script src="/next.js"></script><link rel="stylesheet" href="/next.css">',
                encoding='utf-8')
            self.assertEqual(read_web_assets(root), ('next.js', 'next.css'))
            names = ('next.js', 'next.css', *REPORT_ASSETS)
            for name in names:
                (web / name).write_text('/* fixture */', encoding='utf-8')
            check_web_assets(root)
            for name in names:
                (web / name).unlink()
                with self.subTest(name=name):
                    with self.assertRaises(RuntimeError) as error:
                        check_web_assets(root)
                    self.assertIn('Missing web/' + name, str(error.exception))
                    self.assertIn('Extract the entire ZIP', str(error.exception))
                (web / name).write_text('/* fixture */', encoding='utf-8')

    def test_every_script_and_style_has_a_declared_use(self):
        files = {file.name for file in (ROOT / 'web').iterdir() if file.suffix in ('.js', '.css')}
        self.assertIsInstance(web_app.WEB_ASSETS, tuple)
        self.assertEqual(files, set(web_app.WEB_ASSETS) | set(REPORT_ASSETS))
        self.assertTrue(set(REPORT_ASSETS).isdisjoint(web_app.WEB_ASSETS))

    def test_startup_and_packaged_asset_probe_from_an_isolated_home(self):
        with test_directory() as home, patch.dict(os.environ, {
            'HOME': home, 'USERPROFILE': home, 'CHATARCHIVE_DATA_DIR': home,
            'NO_PROXY': '127.0.0.1', 'no_proxy': '127.0.0.1',
        }):
            result = subprocess.run([sys.executable, str(ROOT / 'app.py'), '--check'], cwd=home,
                                    capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b'Startup check passed', result.stdout)
            with running_server() as server:
                url = f'http://127.0.0.1:{server.server_port}/'
                with urllib.request.urlopen(url, timeout=5) as response:
                    page = response.read().decode('utf-8')
                self.assertEqual(parse_web_assets(page), web_app.WEB_ASSETS)
                check_packaged_assets(url, page)
                with self.assertRaisesRegex(AssertionError, 'entry page'):
                    check_packaged_assets(url, page + '<p>Outdated copy</p>')
                for name in (*REPORT_ASSETS, 'index.html', 'unlisted.js'):
                    with self.subTest(name=name):
                        with self.assertRaises(urllib.error.HTTPError) as error:
                            urllib.request.urlopen(url + name, timeout=5).close()
                        with error.exception as response:
                            self.assertEqual(response.code, 404)
