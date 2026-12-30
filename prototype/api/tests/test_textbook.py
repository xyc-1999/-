from unittest import TestCase

from app.services.textbook import InvalidDocument, chunks, parse


class TextbookTests(TestCase):
    def test_cross_page_and_chapter(self):
        lines = [(1, 0, "# 几何"), (1, 1, "例1 求面积"), (2, 0, "解：底乘高除以二"),
                 (2, 1, "$$"), (2, 2, "S=bh/2"), (2, 3, "$$"), (2, 4, "# 代数"), (2, 5, "方程")]
        a, b = chunks(lines, "数学")
        self.assertEqual((a["chapter"], a["page"], a["end_page"]), ("几何", 1, 2))
        self.assertIn("$$\nS=bh/2\n$$", a["body"])
        self.assertEqual((b["chapter"], b["body"]), ("代数", "方程"))

    def test_formula_integrity(self):
        _, lines = parse("前言内容简介$a+b=c$结尾".encode(), ".md")
        parts = list(chunks(lines, "代数", 10, 2))
        self.assertTrue(any("$a+b=c$" in p["body"] for p in parts))
        self.assertTrue(all(len(p["body"]) <= 10 for p in parts))
        with self.assertRaises(InvalidDocument):
            list(chunks([(1, 1, "$$a+b")], "数学"))

    def test_scan_and_invalid_text(self):
        from reportlab.pdfgen.canvas import Canvas
        from io import BytesIO
        data = BytesIO()
        pdf = Canvas(data)
        pdf.rect(10, 10, 50, 50)
        pdf.showPage()
        pdf.save()
        with self.assertRaisesRegex(InvalidDocument, "NO_TEXT_LAYER"):
            parse(data.getvalue(), ".pdf")
        with self.assertRaises(InvalidDocument):
            parse(b"\xff", ".txt")

    def test_kb_sql_uses_utc_timestamp_consistently(self):
        import re
        from pathlib import Path

        app_dir = Path(__file__).resolve().parents[1] / "app"
        for py_file in app_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf8")
            self.assertIsNone(
                re.search(r"\bNOW\s*\(", text, re.I),
                f"{py_file} 仍包含 NOW()，请统一为 UTC_TIMESTAMP(6)",
            )

        kb_worker = (app_dir / "workers" / "knowledge.py").read_text(encoding="utf8")
        self.assertIn("UTC_TIMESTAMP(6)", kb_worker)
        for stmt in re.findall(r"(?:INSERT|REPLACE)\s+INTO\s+kb_outbox[^\"']*", kb_worker, re.I):
            self.assertIn("UTC_TIMESTAMP(6)", stmt)

        admin_route = (app_dir / "routes" / "admin.py").read_text(encoding="utf8")
        self.assertIn(
            "INSERT INTO kb_outbox(job_id,available_at) VALUES(:j,UTC_TIMESTAMP(6))",
            admin_route,
        )
