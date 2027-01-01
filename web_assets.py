"""Read the desktop asset allowlist from the entry page, independent of cwd."""

from html.parser import HTMLParser
from pathlib import Path
import re


# Report writers embed these files directly. The desktop server must not serve them.
REPORT_ASSETS = ('report.js', 'report.css', 'report_png.js', 'report_method.js', 'group-report.css')
_LOCAL_FILE = re.compile(r'/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.(js|css)')


class _AssetParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.names = []
        self.seen = set()

    def handle_starttag(self, tag, attrs):
        if tag not in ('script', 'link'):
            return
        fields = dict(attrs)
        location = f'web/index.html line {self.getpos()[0]}'
        if len(fields) != len(attrs):
            raise ValueError(f'Duplicate attributes in <{tag}> at {location}')
        if tag == 'script' and 'src' in fields:
            url, extension = fields['src'], 'js'
        elif tag == 'link' and 'stylesheet' in (fields.get('rel') or '').lower().split():
            url, extension = fields.get('href'), 'css'
        else:
            return
        match = _LOCAL_FILE.fullmatch(url or '')
        if not match or match[1] != extension:
            raise ValueError(f'Expected /filename.{extension} at {location}, got {url!r}')
        name = url[1:]
        # Windows and most macOS volumes treat case variants as the same file.
        key = name.lower()
        if key in REPORT_ASSETS:
            raise ValueError(f'Report-only asset {name} at {location}')
        if key in self.seen:
            raise ValueError(f'Duplicate asset {name} at {location}')
        self.seen.add(key)
        self.names.append(name)


def parse_web_assets(page: str) -> tuple[str, ...]:
    """Return public filenames in declaration order, without the leading slash."""
    parser = _AssetParser()
    parser.feed(page)
    parser.close()
    if not parser.names:
        raise ValueError('No desktop assets declared in web/index.html')
    return tuple(parser.names)


def _required(root: Path, name: str) -> Path:
    path = root / 'web' / name
    if not path.is_file():
        raise RuntimeError(f'Missing web/{name}. Extract the entire ZIP before launching ChatArchiveTool.')
    return path


def read_web_assets(root: Path) -> tuple[str, ...]:
    return parse_web_assets(_required(root, 'index.html').read_text(encoding='utf-8'))


def check_web_assets(root: Path) -> None:
    """Check the whole package after startup logging is available."""
    for name in (*read_web_assets(root), *REPORT_ASSETS):
        _required(root, name)
