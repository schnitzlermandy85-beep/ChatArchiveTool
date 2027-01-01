"""Keep public desktop assets portable and useful when the source tree is absent."""
from pathlib import PurePosixPath
import posixpath
import re
import unittest
from urllib.parse import unquote, urlsplit

from scripts.build_release import RELEASE_FILES, ROOT


class ReleaseFilesTests(unittest.TestCase):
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
