"""Static workspace checks use only the standard library and synthetic snippets."""
from pathlib import Path
import tempfile
import unittest

from scripts.check_frontend import check_frontend


class FrontendContracts(unittest.TestCase):
    def check(self, markup="", **scripts):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            (web / "index.html").write_text(markup, encoding="utf-8")
            for name, code in scripts.items():
                (web / f"{name}.js").write_text(code, encoding="utf-8")
            return check_frontend(web)

    def test_workspace(self):
        problems = check_frontend()
        self.assertFalse(problems, "\n" + "\n".join(problems))

    def test_duplicates_show_both_locations_including_multiline_tags(self):
        errors = self.check('<div id="main"></div>\n<button\n id="main"></button>',
                            modal='const x = document.createElement("dialog");\nx.id = "main";')
        self.assertEqual(len(errors), 2)
        self.assertIn('web/index.html:3: 重复 id="main"', errors[0])
        self.assertIn('web/modal.js:2: 重复 id="main"', errors[1])
        self.assertTrue(all("web/index.html:1" in e for e in errors))

    def test_label_target_types_and_idref_lists(self):
        errors = self.check("""<label for="absent">缺失</label>
<label for="panel">容器</label><div id="panel"></div>
<input type="hidden" id="secret"><label for="secret">不可见</label>
<button id="toggle"
 aria-controls="panel lost"
 aria-describedby="tip panel"
 aria-labelledby="toggle title"></button>
<label for="toggle">切换</label>""")
        self.assertEqual(len(errors), 6)
        for line, name in [(1, "absent"), (2, "panel"), (3, "secret"),
                           (5, "lost"), (6, "tip"), (7, "title")]:
            self.assertTrue(any(f"web/index.html:{line}:" in e and f'id="{name}"' in e for e in errors))

    def test_svg_and_templates_share_one_document(self):
        errors = self.check('<svg><symbol id="ok"/><use href="#missing"/></svg>', history="""
dialog.innerHTML = `<label for="alias">别名</label>
  <input id="alias" aria-describedby="absent">
  <svg><use href="#ok"/><use xlink:href="#old"/></svg>`;
""", app="document.getElementById('alias');")
        self.assertEqual(len(errors), 3)
        self.assertIn('web/index.html:1: <use href> 引用的 id="missing"', errors[0])
        self.assertIn('web/history.js:3: aria-describedby 引用的 id="absent"', errors[1])
        self.assertIn('web/history.js:4: <use xlink:href> 引用的 id="old"', errors[2])

    def test_generated_fixed_ids_and_screenshot_lookup(self):
        errors = self.check('<input id="shot-page">', views="""
const e=id=>document.getElementById('shot-'+id);
function button(id, label) { const b = document.createElement('button'); b.id=id; return b; }
button('prev', '上一条');
dialog.setAttribute("id", "dialog");
dialog.setAttribute("aria-labelledby", "title");
label.htmlFor = "prev";
title.id = "title";
e('page'); $('prev'); $('dialog');
e('missing');
dialog.setAttribute('aria-controls', 'prev unknown');
""")
        self.assertEqual(len(errors), 2)
        self.assertIn('web/views.js:10: e() 引用的 id="shot-missing"', errors[0])
        self.assertIn('web/views.js:11: aria-controls 引用的 id="unknown"', errors[1])

    def test_literal_lookups_ignore_comments_strings_and_runtime_expressions(self):
        errors = self.check('<input id="known">', app="""
// $('not-a-call')
/* document.getElementById("example"); */
const help = "$('ignored')";
$('prefix-' + id); $(`row-${id}`);
row.dataset.id = 'unknown';
$('unknown');
$( /* comment */ "typo" );
document.getElementById(`missing`);
document.querySelectorAll('#known, #wrong input, [href="#fragment"]');
""")
        self.assertEqual(len(errors), 4)
        for line, name in enumerate(("unknown", "typo", "missing", "wrong"), 7):
            self.assertTrue(any(f"web/app.js:{line}:" in e and f'id="{name}"' in e for e in errors))

    def test_report_scripts_are_separate_and_cannot_satisfy_workspace_references(self):
        errors = self.check(app="$('print-button');", report="b.id = 'print-button';",
                            report_method="$('method-figure');", report_png="$('report-only');")
        self.assertEqual(len(errors), 1)
        self.assertIn("web/app.js:1", errors[0])
