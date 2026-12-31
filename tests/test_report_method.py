"""Offline methods artwork and the boundary to an external illustration tool."""
from html import unescape
import re
import unittest
from xml.etree import ElementTree as ET

from relationship_report import render_report
from report_method import COMMAND, method_svg, paperbanana_brief


class MethodFigureTests(unittest.TestCase):
    def test_only_current_method_path_is_included(self):
        for mode, state, route, active in [
            ("local", "not_requested", "local", "本地统计"),
            ("ai", "succeeded", "ai", "统计与解读"),
            ("local", "failed", "fallback", "回退本地"),
        ]:
            with self.subTest(route=route):
                report = render_report({"mode": mode, "aiStatus": {"state": state}})
                self.assertIn(method_svg(route), report)
                self.assertIn(active, paperbanana_brief(route))
                self.assertIn('id="method-dialog"', report)
                self.assertIn('id="method-import"', report)
                self.assertIn('id="method-save"', report)
                self.assertIn('id="method-tools"', report)
                self.assertNotIn('<script src=', report)

    def test_brief_and_diagram_cannot_inherit_private_report_fields(self):
        marker = "PRIVATE_姓名_1876234"
        report = render_report({
            "mode": "ai", "aiStatus": {"state": "succeeded", "model": marker},
            "participants": [{"id": "P1", "name": marker}], "summary": marker,
            "analysisRequirements": marker + "</pre><code>",
            "findings": [{"observation": marker}], "stats": {"messageCount": 1876234},
            "relationshipLabel": marker, "generatedAt": "2026-01-03T18:12:05",
        })
        dialog = report[report.index('<dialog '):report.index('</dialog>')]
        self.assertNotIn(marker, dialog)
        self.assertNotIn("2026-01-03", dialog)
        self.assertNotIn("1,876,234", dialog)
        self.assertIn(COMMAND, unescape(dialog))
        self.assertIn(paperbanana_brief("ai"), unescape(dialog))
        self.assertNotIn(marker, re.search(r'<svg id="method-svg".*?</svg>', report).group())
        with self.assertRaises(KeyError):
            paperbanana_brief(marker)

    def test_svg_is_standalone_and_never_loads_a_resource(self):
        for mode in ("local", "ai", "fallback"):
            doc = ET.fromstring(method_svg(mode))
            self.assertEqual(doc.tag, '{http://www.w3.org/2000/svg}svg')
            self.assertEqual(len(doc.findall('{*}g')), 4)
            self.assertEqual(len(doc.findall('.//{*}text')), 8)
            self.assertIn("文字脱敏", doc.get("aria-label"))
            for item in doc.iter():
                self.assertIn(item.tag.split("}")[-1], {"svg", "g", "path", "rect", "text", "title"})
                self.assertNotIn("href", item.attrib)

    def test_command_is_a_single_explicit_external_candidate(self):
        self.assertIn("skill/run.py --content-file paperbanana-method.txt", COMMAND)
        self.assertIn("--num-candidates 1 --max-critic-rounds 1 ", COMMAND)
        self.assertIn("--task diagram", COMMAND)
        self.assertNotIn("report-data.json", COMMAND)
        self.assertNotIn("report.html", COMMAND)
        self.assertNotIn("api-key", COMMAND)
