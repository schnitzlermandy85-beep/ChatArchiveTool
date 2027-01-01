"""Keep public desktop assets portable and useful when the source tree is absent."""
from pathlib import Path, PurePosixPath
import posixpath
import re
import tempfile
import unittest
from urllib.parse import unquote, urlsplit

from scripts.build_release import RELEASE_FILES, ROOT
from scripts.runtime_assets import runtime_files, VENDOR_LICENSES


class ReleaseFilesTests(unittest.TestCase):
    def test_bundled_example_identifies_synthetic_data_and_excludes_private_fields(self):
        from relationship_report import DEMO_NOTICE
        from scripts.sample_report import OUTPUT, render_example

        # SVG decimal rounding may differ between CPU architectures. Check
        # content here and leave byte-level regeneration to sample_report.py.
        for page in (render_example(), OUTPUT.read_text(encoding='utf-8')):
            self.assertIn(DEMO_NOTICE, page)
            self.assertIn('1,724', page)
            for private in ('demo-other', '合成参与者乙', 'evidenceIds', str(ROOT), '127.0.0.1:'):
                self.assertNotIn(private, page)

    def test_desktop_data_contains_no_local_caches_or_retired_mac_readers(self):
        names = runtime_files(ROOT)
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(set(VENDOR_LICENSES) <= set(names))
        self.assertIn('web/index.html', names)
        self.assertIn('web/report.css', names)
        self.assertIn('vendor/wechat_export/exporter_core.py', names)
        for name in names:
            self.assertNotRegex(name, r'__pycache__|\.pyc$|\.local\.|vendor/wechat_(live|mac)/')

    def test_ignored_files_do_not_enter_a_build_and_missing_assets_fail_early(self):
        expected = runtime_files(ROOT)
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name in (*expected, 'vendor/licenses/extra.txt', 'vendor/__pycache__/local.pyc',
                     'web/local-history.local.json', 'web/test.css'):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((ROOT / name).read_bytes() if name == 'web/index.html' else b'sample')
        self.assertEqual(runtime_files(root), expected)
        (root / 'web/report.css').unlink()
        with self.assertRaisesRegex(ValueError, r'web/report\.css'):
            runtime_files(root)

    def test_version_matches_user_facing_documents(self):
        version = (ROOT / 'VERSION').read_text(encoding='ascii').strip()
        self.assertRegex(version, r'^v\d+\.\d+\.\d+$')
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(re.search(r'\bv\d+\.\d+\.\d+\b', readme)[0], version)
        notes = (ROOT / 'docs/release-notes.md').read_text(encoding='utf-8')
        self.assertEqual(notes.splitlines()[0], f'# ChatArchiveTool {version}')

    def test_files_are_reviewed_portable_paths(self):
        self.assertEqual(len({name.casefold() for name in RELEASE_FILES}), len(RELEASE_FILES))
        examples = {
            'examples/sample-report.html',
            'examples/synthetic-chat/README.txt',
            'examples/synthetic-chat/messages.jsonl',
        }
        for name in RELEASE_FILES:
            with self.subTest(name=name):
                path = PurePosixPath(name)
                self.assertFalse(path.is_absolute())
                self.assertEqual(str(path), name)
                self.assertNotRegex(name, r'[:\\]|(^|/)\.|\.local\.')
                if name not in examples | {'README.md', 'THIRD_PARTY_NOTICES.md'}:
                    self.assertEqual(path.parts[0], 'docs')
                    self.assertIn(path.suffix, {'.md', '.txt', '.png', '.gif'})
                target = ROOT / name
                self.assertEqual(target.resolve(strict=True), target)
                self.assertTrue(target.is_file())
                self.assertGreater(target.stat().st_size, 0)

    def test_offline_document_links_resolve_inside_zip(self):
        for name in RELEASE_FILES:
            if not name.endswith('.md'):
                continue
            document = (ROOT / name).read_text(encoding='utf-8')
            for link in re.findall(r'\]\(([^)\n]+)\)', document):
                url = urlsplit(link)
                if url.scheme in {'http', 'https'} or link.startswith('#'):
                    continue
                with self.subTest(source=name, link=link):
                    self.assertFalse(url.scheme or url.netloc)
                    path = posixpath.join(posixpath.dirname(name), unquote(url.path))
                    self.assertIn(posixpath.normpath(path), RELEASE_FILES)
