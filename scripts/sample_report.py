"""Rebuild the public example from the bundled synthetic chat, always offline."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'examples/synthetic-chat/messages.jsonl'
OUTPUT = ROOT / 'examples/sample-report.html'
_GENERATED = re.compile(r'(?<=<span>生成于 )\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?=</span>)')


def render_example():
    from relationship import analyze_prepared, prepare_analysis
    from relationship_report import DEMO_NOTICE, render_report

    if SOURCE.resolve(strict=True) != SOURCE:
        raise ValueError('请恢复仓库内置的合成示例文件。')
    job = prepare_analysis(SOURCE, 'friend', {'mode': 'local'})
    report = analyze_prepared(job, log=lambda _: None)
    if report['mode'] != 'local' or report['coverage']['sentMessageCount']:
        raise ValueError('示例只能使用本机分析。')
    report['summary'] = DEMO_NOTICE + report['summary']
    html = render_report(report)
    if DEMO_NOTICE not in html or str(ROOT) in html or 'evidenceIds' in html:
        raise ValueError('请检查示例说明和公开字段。')
    return html


def main():
    sys.path.insert(0, str(ROOT))
    parser = argparse.ArgumentParser(description='用内置合成对话检查随包示例，不读取用户档案。')
    parser.add_argument('--write', action='store_true', help='更新 examples/sample-report.html')
    args = parser.parse_args()
    expected = render_example()
    if OUTPUT.is_file() and _GENERATED.sub('', OUTPUT.read_text('utf-8')) == _GENERATED.sub('', expected):
        print('随包示例与当前离线报告一致。')
        return 0
    if not args.write:
        print('随包示例需要更新。请运行 python scripts/sample_report.py --write 并检查版式。')
        return 1
    if OUTPUT.parent.resolve() != OUTPUT.parent or OUTPUT.is_symlink():
        raise ValueError('示例输出路径不能指向其他位置。')
    with tempfile.TemporaryDirectory(dir=OUTPUT.parent) as temp:
        draft = Path(temp) / OUTPUT.name
        draft.write_bytes(expected.encode('utf-8'))
        os.replace(draft, OUTPUT)
    print('已更新 examples/sample-report.html，请检查网页和打印预览。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
