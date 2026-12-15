"""MinerU 本地文本层解析与章节分片。"""
import json
from html import unescape
import os
import re
import subprocess
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory


class InvalidDocument(ValueError):
    pass


def flatten(node):
    if isinstance(node, list):
        return "".join(map(flatten, node))
    if isinstance(node, dict):
        return flatten(node.get("content", node.get("blocks", [])))
    return node if isinstance(node, str) else ""


def clean_table(text):
    """只处理识别到的 HTML 表格，保留数学不等式与单元格分隔。"""
    if not re.search(r"<(?:table|tr|td|th)\b", text, re.I):
        return text
    text = re.sub(r"<(?:br|/tr|/p)\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</t[dh]>", " | ", text, flags=re.I)
    for tag, mark in (("sub", "_"), ("sup", "^")):
        text = re.sub(fr"<{tag}>(.*?)</{tag}>", lambda m: mark+"{"+m[1]+"}", text, flags=re.I|re.S)
    text = re.sub(r"</?(?:table|thead|tbody|tfoot|tr|td|th|span|i|em|strong|b|p|div|font)\b[^>]*>", "", text, flags=re.I)
    return "\n".join(unescape(row.rstrip(" |")) for row in text.splitlines() if row.strip(" |"))


def parse(data, suffix):
    if suffix != ".pdf":
        try:
            body = data.decode("utf-8-sig")
        except UnicodeError:
            raise InvalidDocument("INVALID_UTF8") from None
        if not body.strip() or "\0" in body:
            raise InvalidDocument("EMPTY_OR_BINARY")
        return "utf8-v1", [(None, i, line) for i, line in enumerate(body.splitlines(), 1)]
    if os.getenv("KB_PDF_PARSER","mineru") != "mineru":
        raise InvalidDocument("INVALID_PARSER")
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(data) as pdf:
        count = len(pdf)
        for page in pdf:
            from contextlib import closing
            with closing(page.get_textpage()) as layer:
                if not layer.get_text_bounded().strip():
                    raise InvalidDocument("NO_TEXT_LAYER")
            page.close()
    with TemporaryDirectory() as temp:
        src = Path(temp) / "book.pdf"
        src.write_bytes(data)
        out = Path(temp) / "out"
        subprocess.run([os.getenv("KB_MINERU_EXECUTABLE","mineru-kit"), "parse", str(src), "--output", str(out),
                        "--format", "middle_json", "--tier", "flash", "--ocr-mode", "txt"],
                       timeout=600, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        result = json.loads((out / "book.json").read_text(encoding="utf8"))
    pages = result["pages"]
    if not count or [p["page_idx"] for p in pages] != list(range(count)):
        raise InvalidDocument("PAGE_COVERAGE")
    lines = []
    for page in pages:
        before = len(lines)
        for i, block in enumerate(page["blocks"]):
            if block["type"] in ("page_number", "header", "footer"):
                continue
            text = clean_table(flatten(block)).strip()
            if not text:
                continue
            if block["type"] in ("title", "heading"):
                text = "# " + text
            if block["type"] in ("equation", "interline_equation"):
                text = "$$" + text.strip("$") + "$$"
            lines.extend((page["page_idx"] + 1, block.get("index", i), t) for t in text.splitlines())
        if len(lines) == before:
            raise InvalidDocument("PAGE_COVERAGE")
    return "mineru-" + version("mineru"), lines


heading = re.compile(r"^(?:#{1,6}\s+|第[一二三四五六七八九十百零\d]+[章节单元])")
example = re.compile(r"^(?:【?例(?:题|\s*\d)|Example\s+\d)", re.I)


def units(lines, limit):
    pending = []
    close = None
    for page, block, raw in lines:
        text = raw.strip()
        if not text:
            continue
        if close or "$$" in text or r"\[" in text or text.startswith("~~~") or text.startswith(chr(96)*3):
            pending.append(text)
            if not close:
                start = page, block
                opening = next(x for x in ("$$", r"\[", "~~~", chr(96)*3) if x in text)
                close = r"\]" if opening == r"\[" else opening
                text = text.split(opening, 1)[1]
            if close in text:
                yield *start, page, block, "\n".join(pending)
                pending, close = [], None
            continue
        # 分行时保持行内公式完整。
        buf = ""
        for piece in re.split(r"(\$[^$\n]+\$|\\\(.*?\\\))", text):
            if not piece:
                continue
            atomic = piece.startswith(("$", r"\("))
            while len(buf) + len(piece) > limit:
                room = limit - len(buf)
                cut = 0 if atomic else max(piece.rfind("。", 0, room) + 1, 0) or room
                if not buf and not cut:
                    raise InvalidDocument("FORMULA_TOO_LONG")
                yield page, block, page, block, buf + piece[:cut]
                buf, piece = "", piece[cut:]
            buf += piece
        if buf:
            yield page, block, page, block, buf
    if pending:
        raise InvalidDocument("UNCLOSED_FORMULA")


def chunks(lines, title, limit=800, overlap=120):
    if not 0 <= overlap < limit:
        raise InvalidDocument("INVALID_CHUNK_CONFIG")
    chapter, group = title, []
    def pack():
        return dict(chapter=chapter, page=group[0][0], end_page=group[-1][2],
                    first_block=group[0][1], last_block=group[-1][3],
                    body="\n".join(x[4] for x in group))
    for unit in units(lines, limit):
        text = unit[4]
        if len(text) > limit:
            raise InvalidDocument("FORMULA_TOO_LONG")
        if heading.match(text) or example.match(text) or re.match(r"^【?(定义|定理|学习任务|知识点)", text):
            if group:
                yield pack()
                group = []
            if heading.match(text):
                chapter = text.lstrip("# ").strip()[:255] or title
                continue
        if group and sum(len(x[4])+1 for x in group) + len(text) > limit:
            yield pack()
            while group and sum(len(x[4])+1 for x in group) > min(overlap, limit-len(text)):
                group.pop(0)
        group.append(unit)
    if group:
        yield pack()
