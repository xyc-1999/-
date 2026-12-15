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
