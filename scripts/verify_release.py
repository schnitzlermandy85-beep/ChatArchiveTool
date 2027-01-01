"""Read-only ZIP checks against the checkout that produced the desktop release.

python scripts/verify_release.py dist/release
python scripts/verify_release.py one.zip two.zip
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import stat
import sys
import unicodedata
from zipfile import BadZipFile, ZipFile
import zlib

if __name__ == "__main__":
    sys.dont_write_bytecode = True

if __package__:
    from .build_release import RELEASE_FILES, ROOT
    from .runtime_assets import runtime_files
else:  # Running scripts/verify_release.py or called by scripts/build_release.py.
    from build_release import RELEASE_FILES, ROOT
    from runtime_assets import runtime_files
    sys.path.insert(0, str(ROOT))  # runtime_files imports this checkout's web_assets.


_NAME = re.compile(r"ChatArchiveTool-(dev|v\d+\.\d+\.\d+)-(Windows-x64|macOS-Intel|macOS-AppleSilicon)\.zip")
_CONTENTS = "ChatArchiveTool.app/Contents/"
_PRIVATE = {
    ".git", ".venv", ".wechat-packages", ".test-work", ".test-temp", ".pytest_cache",
    "tests", "test-results", "playwright-report", "node_modules", "exports", "archives",
    "outputs", "relationship-reports", "reports", "logs", "chunks", "components", "models",
    "report.html", "report-data.json", "manifest.json", "media-manifest.json",
    "security.json", "credentials.json", "transcription-cache.json", "analysis.txt",
}
_TEXT = (".md", ".txt", ".html", ".js", ".css", ".jsonl", ".py", "LICENSE", "NOTICE")
_PRIVATE_EXT = (".log", ".db", ".sqlite", ".sqlite3", ".jsonl", ".key", ".pfx", ".p12")
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)


def _checksum(path):
    sidecar = path.with_suffix(".zip.sha256")
    if sidecar.is_symlink() or not sidecar.is_file():
        raise ValueError(f"缺少独立校验文件 {sidecar.name}")
    with sidecar.open("rb") as source:
        line = source.read(1024)
    # A carriage return would become part of the filename for macOS shasum.
    match = re.fullmatch(rb"([\da-fA-F]{64})  ([^\r\n]+)\n?", line)
    if not match or match[2] != path.name.encode("ascii"):
        raise ValueError(f"{sidecar.name} 格式或文件名不匹配，请使用双空格和 LF 换行")
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != match[1].decode().lower():
        raise ValueError(f"SHA-256 与 {sidecar.name} 不一致")


def _unsafe(part):
    return (not part or part.endswith((" ", ".")) or _DEVICE.fullmatch(part)
            or re.search(r'[\x00-\x1f\\:<>"|?*]', part))


def _link(archive, info, name):
    # PyInstaller cross-links Resources and Frameworks. Only leading ".."
    # can go up: traversing a different link before ".." is ambiguous.
    if not name.startswith(_CONTENTS) or info.file_size > 4096:
        raise ValueError(f"非法符号链接 {name}")
    try:
        target = archive.read(info).decode("utf-8").split("/")
    except UnicodeDecodeError as exc:
        raise ValueError(f"无法读取符号链接目标 {name}") from exc
    depth = name[len(_CONTENTS):].count("/")
    while target and target[0] == "..":
        depth -= 1
        target.pop(0)
    if depth < 0 or not target or any(_unsafe(part) for part in target):
        raise ValueError(f"危险符号链接 {name}")


def _members(archive, root, mac):
    """Index files without extracting. Block aliases and writing below links."""
    seen, files, parents, metadata = set(), set(), set(), set()
    members = {}
    for info in archive.infolist():
        raw = info.orig_filename.removesuffix("/")
        parts = raw.split("/")
        if (raw != info.filename.removesuffix("/") or len(parts) > 128
                or any(_unsafe(part) for part in parts)):
            raise ValueError(f"危险成员路径 {raw!r}")
        key = unicodedata.normalize("NFC", raw).casefold()
        if key in seen:
            raise ValueError(f"重复成员 {raw}")
        seen.add(key)
        parents.update(key[:i] for i, c in enumerate(key) if c == "/")
        if not info.is_dir():
            files.add(key)
        mode = stat.S_IFMT(info.external_attr >> 16)
        if mode not in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG, stat.S_IFLNK):
            raise ValueError(f"非法成员类型 {raw}")
        if mac and parts[0] == "__MACOSX":
            # ditto stores AppleDouble attributes outside the actual bundle.
            if (mode == stat.S_IFLNK or (not info.is_dir() and not parts[-1].startswith("._"))
                    or (len(parts) > 1 and parts[1] not in (root, "._" + root))):
                raise ValueError(f"异常 macOS 元数据 {raw}")
            if len(parts) > 1:
                target = key.split("/", 1)[1]
                if not info.is_dir():
                    head, separator, leaf = target.rpartition("/")
                    target = head + separator + leaf.removeprefix("._")
                metadata.add(target)
            continue
        if parts[0] != root or (len(parts) == 1 and not info.is_dir()):
            raise ValueError(f"成员与外层文件名不匹配 {raw}")
        name = "/".join(parts[1:])
        if mode == stat.S_IFLNK:
            if not mac or info.is_dir():
                raise ValueError(f"非法符号链接 {name}")
            _link(archive, info, name)
        if name:
            members[name] = info
    conflicts = files & parents
    if conflicts:
        raise ValueError(f"文件或链接包含子路径 {min(conflicts)}")
    orphans = metadata - seen - parents
    if orphans:
        raise ValueError(f"macOS 元数据缺少对应成员 {min(orphans)}")
    return members


def _matches(archive, info, source):
    if source.resolve() != source:
        raise ValueError(f"源码文件指向其他位置 {source.name}")
    expected = source.read_bytes()
    text = source.name == "VERSION" or source.name.endswith(_TEXT)
    if info.file_size > len(expected) * (2 if text else 1):
        return False
    actual = archive.read(info)
    if text:
        # Git may check out text as CRLF on a Windows builder.
        return actual.replace(b"\r\n", b"\n") == expected.replace(b"\r\n", b"\n")
    return actual == expected


def _unexpected(name, info, expected, app, resources):
    if name in expected and not info.is_dir():
        return False
    if info.is_dir() and any(key.startswith(name + "/") for key in expected):
        return False
    parts = name.casefold().split("/")
    if parts[-1].endswith(_PRIVATE_EXT):
        return True
    if any(p in _PRIVATE or p.startswith((".env", "聊天记录-", "report-test-")) or ".local." in p
           for p in parts):
        return True
    # Only allow platform-specific dependencies outside the reviewed data trees.
    if name.casefold().startswith(tuple(resources.casefold() + d for d in ("web/", "vendor/", "examples/"))):
        return True
    return not (name.startswith((app, "licenses/")) or (name == "licenses" and info.is_dir()))


def _check_contents(archive, root, mac):
    app = _CONTENTS if mac else "ChatArchiveTool/"
    resources = app + ("Resources/" if mac else "_internal/")
    launchers = ((app + "MacOS/ChatArchiveTool", app + "MacOS/ChatArchiveToolBackend")
                 if mac else (app + "ChatArchiveTool.exe",))
    expected = {name: ROOT / name for name in RELEASE_FILES}
    expected.update({resources + name: ROOT / name for name in runtime_files(ROOT)})
    members = _members(archive, root, mac)
    bad = archive.testzip()
    if bad:
        raise ValueError(f"ZIP 成员 CRC 校验失败 {bad}")
    for name in launchers:
        info = members.get(name)
        if not info or info.is_dir() or not info.file_size or stat.S_ISLNK(info.external_attr >> 16):
            raise ValueError(f"主程序缺失或无效 {name}")
        if mac and not ((info.external_attr >> 16) & 0o111):
            raise ValueError(f"主程序缺少执行权限 {name}")
    missing, docs, assets, unexpected = [], [], [], []
    for name, source in expected.items():
        info = members.get(name)
        if not info or info.is_dir() or stat.S_ISLNK(info.external_attr >> 16):
            missing.append(name)
        elif not _matches(archive, info, source):
            (assets if name.startswith(resources) else docs).append(name)
    for name, info in members.items():
        if name not in launchers and _unexpected(name, info, expected, app, resources):
            unexpected.append(name)
    issues = (("缺少", missing), ("随包资料与当前源码不一致", docs),
              ("应用资源与当前源码不一致", assets), ("意外夹带", unexpected))
    problems = [f"{label} {len(names)} 项（{'、'.join(names[:3])}）" for label, names in issues if names]
    if problems:
        raise ValueError("，".join(problems))


def verify_archive(path):
    """Return None on success, otherwise raise ValueError. Never run the package."""
    path = Path(path)
    try:
        match = _NAME.fullmatch(path.name)
        if not match:
            raise ValueError("文件名应为 ChatArchiveTool-版本-平台.zip，平台须为 Windows-x64、macOS-Intel 或 macOS-AppleSilicon")
        version = (ROOT / "VERSION").read_text(encoding="ascii").strip()
        if match[1] not in ("dev", version):
            raise ValueError(f"文件名版本与 VERSION（{version}）不一致")
        if path.is_symlink() or not path.is_file():
            raise ValueError("请选择独立 ZIP 文件")
        _checksum(path)
        with ZipFile(path) as archive:
            _check_contents(archive, path.stem, match[2].startswith("macOS"))
    except (BadZipFile, EOFError, OSError, RuntimeError, zlib.error) as exc:
        raise ValueError(f"无法读取发布包或源码资源（{exc}）") from exc


def _archives(path):
    if not path.is_dir():
        return [path]
    # Also accept the per-platform subdirectories from downloaded CI artifacts.
    folders = [path] + [p for p in path.iterdir() if not p.is_symlink() and p.is_dir()]
    found = sorted(p for folder in folders for p in folder.glob("ChatArchiveTool-*.zip"))
    if not found:
        raise ValueError("当前目录及一级子目录中没有 ChatArchiveTool-*.zip")
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读核对发布 ZIP、SHA-256 和当前源码资源。")
    parser.add_argument("paths", metavar="路径", type=Path, nargs="+", help="ZIP 文件或成品目录")
    args = parser.parse_args(argv)
    failed = False
    for path in args.paths:
        try:
            archives = _archives(path)
        except (OSError, ValueError) as exc:
            print(f"失败 {path}：{exc}", file=sys.stderr)
            failed = True
            continue
        for archive in archives:
            try:
                verify_archive(archive)
                print(f"通过 {archive}")
            except ValueError as exc:
                print(f"失败 {archive}：{exc}", file=sys.stderr)
                failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
