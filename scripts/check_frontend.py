"""Check workspace DOM references with python scripts/check_frontend.py.

Only literal references are checked. Runtime IDs, computed selectors and
element lifetimes still need the browser tests. Reports have their own DOM.
"""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import sys


WEB = Path(__file__).resolve().parents[1] / "web"
_ARIA = {"aria-labelledby", "aria-describedby", "aria-controls"}
_LABELABLE = {"button", "input", "meter", "output", "progress", "select", "textarea"}


class _Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = {}
        self.refs = []
        self.errors = []

    def markup(self, filename, line, text):
        self.reset()
        self.filename = filename
        self.first_line = line
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        # Report the attribute's own line for wrapped tags.
        raw = self.get_starttag_text()
        if tag == "input" and (dict(attrs).get("type") or "").lower() == "hidden":
            tag = "input[type=hidden]"
        for key, value in attrs:
            if not (key in _ARIA or key == "id" or (tag == "label" and key == "for")
                    or (tag == "use" and key in {"href", "xlink:href"})):
                continue
            match = re.search(r"\s(" + key + r")(?=[\s=>/])", raw, re.I)
            line = self.first_line + self.getpos()[0] - 1
            if match:
                line += raw.count("\n", 0, match.start(1))
            self.attribute(f"{self.filename}:{line}", key, value or "", tag)

    def attribute(self, where, key, value, tag=None):
        if "${" in value:
            return
        if not value.strip():
            self.errors.append(f"{where}: {key} 为空")
        elif key == "id":
            if re.search(r"\s", value):
                self.errors.append(f'{where}: id="{value}" 含空白字符')
            elif value in self.ids:
                self.errors.append(f'{where}: 重复 id="{value}"，首次定义在 {self.ids[value][0]}')
            else:
                self.ids[value] = (where, tag)
        elif key in _ARIA:
            for name in value.split():
                self.refs.append((where, key, name))
        elif key in {"href", "xlink:href"}:
            if value.startswith("#"):
                self.refs.append((where, f"<use {key}>", value[1:]))
        elif key == "for":
            self.refs.append((where, "<label for>", value))

    def diagnostics(self):
        errors = self.errors.copy()
        for where, kind, name in self.refs:
            if name not in self.ids:
                errors.append(f'{where}: {kind} 引用的 id="{name}" 不存在')
            elif kind == "<label for>":
                location, tag = self.ids[name]
                if tag and tag not in _LABELABLE and "-" not in tag:
                    errors.append(f'{where}: <label for> 的目标 id="{name}" 是 <{tag}>，'
                                  f'不能关联表单标签，定义在 {location}')
        return errors


# Recognize quoted strings as single tokens so comments, log messages and
# HTML template text never turn into apparent calls to the DOM helpers.
_JS_TOKEN = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?\*/|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|"""
    r"""`(?:\\.|[^`\\])*`|[\w$]+|\S"""
)


def _javascript(doc, filename, source):
    # A few workspace helpers wrap a direct lookup or create a button by ID.
    # Infer their names per file instead of keeping a list of exempt IDs.
    lookups = {"$": "", "getElementById": ""}
    lookups.update(re.findall(
        r"""\bconst\s+(\w+)\s*=\s*id\s*=>\s*document\.getElementById\(\s*['"]([^'"]+)['"]\s*\+\s*id\s*\)""",
        source))
    factories = set(re.findall(
        r"\bfunction\s+(\w+)\s*\(\s*id\b[^)]*\)\s*\{[^{}]*\.id\s*=\s*id\b", source))
    tokens = [m for m in _JS_TOKEN.finditer(source) if not m[0].startswith(("//", "/*"))]
    words = [""] * 4 + [m[0] for m in tokens] + [""]
    line, offset = 1, 0
    for i, token in enumerate(tokens, 4):
        text = token[0]
        if text[0] not in ("'", '"', "`"):
            continue
        line += source.count("\n", offset, token.start())
        offset = token.start()
        where = f"{filename}:{line}"
        value = re.sub(r"""\\(['"`\\])""", r"\1", text[1:-1])
        obj, dot, name, operator = words[i-4:i]
        after = words[i+1]
        if ((dot, name, operator) == (".", "innerHTML", "=")
                or (obj == "insertAdjacentHTML" and operator == ",")):
            doc.markup(filename, line, value)
        elif "${" in value or after == "+":
            continue
        elif (dot, operator) == (".", "=") and obj != "dataset" and name in {"id", "htmlFor"}:
            doc.attribute(where, "for" if name == "htmlFor" else "id", value)
        elif obj == "setAttribute" and dot == "(" and operator == "," and after == ")":
            key = name[1:-1]
            if key in _ARIA or key in {"id", "for"}:
                doc.attribute(where, key, value)
        elif operator == "(" and after == ")" and name in lookups:
            doc.refs.append((where, name + "()", lookups[name] + value))
        elif operator == "(" and name in factories and after in {",", ")"}:
            doc.attribute(where, "id", value)
        elif operator == "(" and after == ")" and name in {"querySelector", "querySelectorAll"}:
            for target in re.findall(r"#([\w-]+)", re.sub(r"\[[^\]]*]", "", value)):
                doc.refs.append((where, name + "()", target))


def check_frontend(web=WEB):
    """Collect all declarations before resolving references across scripts."""
    web = Path(web)
    doc = _Document()
    doc.markup("web/index.html", 1, (web / "index.html").read_text(encoding="utf-8"))
    for script in sorted(web.glob("*.js")):
        if script.name == "report.js" or script.name.startswith("report_"):
            continue
        _javascript(doc, "web/" + script.name, script.read_text(encoding="utf-8"))
    return doc.diagnostics()


def main():
    errors = check_frontend()
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("主界面静态 ID 和引用检查通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
