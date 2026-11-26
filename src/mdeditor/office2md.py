"""워드·파워포인트·엑셀(.docx .pptx .xlsx) → 마크다운. 보기 전용 뷰어와 [MD로 바꾸기]가 함께 쓴다.

- 워드: 문단(제목 스타일 → #), 목록, 표, 그림을 문서 순서대로
- 파워포인트: 슬라이드마다 '## 슬라이드 N — 제목', 글 상자·표·그림, 발표자 메모
- 엑셀: 시트마다 '## 시트 이름'과 표(수식은 마지막으로 계산된 값). 너무 큰 시트는 앞부분만
글·표 중심이라 글꼴·도형 위치·차트는 원본과 다르다 — 원본 모양은 MS Office로 PDF를 만들어 본다(office_pdf).
라이브러리는 쓸 때만 읽는다(프로그램 시작이 느려지지 않게).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from mdeditor.pdf2md import images_dir_for

SUFFIXES = {".docx", ".pptx", ".xlsx", ".xlsm"}
IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "bmp", "webp"}  # 뷰어가 보여 주는 그림만(wmf·emf 등은 뺌)
MAX_ROWS = 2000  # 엑셀 시트 하나에서 보여 줄 최대 행
MAX_COLS = 50


class _Images:
    """꺼낸 그림을 md 옆 '이름_images' 폴더에 쓰고 마크다운 링크를 돌려준다. md가 없으면 그림은 건너뛴다."""

    def __init__(self, md: Path | None) -> None:
        self.md = md
        self.dir = images_dir_for(md) if md else None
        self.n = 0

    def link(self, data: bytes, ext: str, alt: str = "") -> str:
        ext = ext.lower().lstrip(".")
        if self.dir is None or ext not in IMAGE_EXTS:
            return ""
        self.dir.mkdir(exist_ok=True)
        self.n += 1
        name = f"image{self.n:03d}.{ext}"
        (self.dir / name).write_bytes(data)
        return f"![{_esc(alt) or name}]({self.dir.name}/{name})"


def _esc(text: str) -> str:
    return text.replace("[", "\\[").replace("]", "\\]")


def _cell(text) -> str:
    """표 칸 글자: 줄바꿈은 <br>, 세로줄(|)은 이스케이프."""
    if text is None:
        return ""
    s = str(text).strip()
    return s.replace("\\", "\\\\").replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")


def table_md(rows: list[list]) -> str:
    """2차원 목록 → 마크다운 표(첫 행이 머리줄). 칸 수가 다른 행은 빈칸으로 채운다."""
    rows = [[_cell(c) for c in r] for r in rows if r is not None]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    if width == 0:
        return ""
    rows = [r + [""] * (width - len(r)) for r in rows]
    head, body = rows[0], rows[1:]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(lines) + "\n"


# ---------- 워드 ----------
_HEADING = re.compile(r"(?:heading|제목)\s*(\d)", re.I)


def _docx_para(p, images: _Images) -> str:
    from docx.oxml.ns import qn

    text = ""
    for run in p.runs:
        t = run.text
        if t and run.bold and t.strip():
            t = f"**{t.strip()}** " if t.endswith(" ") else f"**{t.strip()}**"
        text += t
        for blip in run._r.iter(qn("a:blip")):  # 글 속 그림
            rid = blip.get(qn("r:embed"))
            part = p.part.related_parts.get(rid) if rid else None
            if part is not None and hasattr(part, "blob"):
                link = images.link(part.blob, Path(part.partname).suffix)
                if link:
                    text += f"\n\n{link}\n\n"
    style = (p.style.name if p.style is not None else "") or ""
    stripped = text.strip()
    if not stripped:
        return ""
    if style.lower() == "title" or style == "제목":
        return f"# {stripped}"
    m = _HEADING.search(style)
    if m:
        return f"{'#' * min(int(m.group(1)) + 1, 6)} {stripped}"  # 문서 제목(Title)이 # 이므로 한 단계 내린다
    if "list" in style.lower() or "목록" in style or p._p.pPr is not None and p._p.pPr.numPr is not None:
        level = 0
        if p._p.pPr is not None and p._p.pPr.numPr is not None and p._p.pPr.numPr.ilvl is not None:
            level = int(p._p.pPr.numPr.ilvl.val or 0)
        return "  " * level + f"- {stripped}"
    return stripped


def docx_to_md(src: Path, md: Path | None = None) -> str:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(str(src))
    images = _Images(md)
    out: list[str] = []
    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            line = _docx_para(Paragraph(child, d), images)
            if line:
                # 목록끼리는 붙이고, 그 밖은 빈 줄로 나눈다
                if out and line.lstrip().startswith("- ") and out[-1].lstrip().startswith("- "):
                    out[-1] += "\n" + line
                else:
                    out.append(line)
        elif tag == "tbl":
            t = Table(child, d)
            rows = []
            for r in t.rows:
                cells, prev = [], None
                for c in r.cells:  # 가로 병합 칸은 같은 칸이 되풀이된다 → 한 번만
                    cells.append("" if c._tc is prev else c.text)
                    prev = c._tc
                rows.append(cells)
            if rows:
                out.append(table_md(rows))
    return "\n\n".join(out).strip() + "\n"


# ---------- 파워포인트 ----------
def _pptx_shapes(shapes, images: _Images, out: list[str], title_shape) -> None:
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.shapes.picture import Picture

    for sh in shapes:
        if sh is title_shape:
            continue
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            _pptx_shapes(sh.shapes, images, out, title_shape)
        elif getattr(sh, "has_table", False) and sh.has_table:
            out.append(table_md([[c.text for c in r.cells] for r in sh.table.rows]))
        elif isinstance(sh, Picture):  # 그림 자리 표시자에 넣은 그림(PlaceholderPicture)도 Picture
            try:
                img = sh.image
            except Exception:  # noqa: BLE001 — 연결만 된 그림 등
                continue
            link = images.link(img.blob, img.ext, getattr(sh, "name", ""))
            if link:
                out.append(link)
        elif getattr(sh, "has_text_frame", False) and sh.has_text_frame:
            lines = []
            for p in sh.text_frame.paragraphs:
                t = "".join(r.text for r in p.runs).strip()
                if t:
                    lines.append("  " * (p.level or 0) + f"- {t}")
            if lines:
                out.append("\n".join(lines))
        elif getattr(sh, "has_chart", False) and sh.has_chart:
            out.append("*(차트 — 원본 모양으로 보기에서 확인)*")


def pptx_to_md(src: Path, md: Path | None = None) -> str:
    from pptx import Presentation

    prs = Presentation(str(src))
    images = _Images(md)
    out: list[str] = []
    for i, slide in enumerate(prs.slides, 1):
        title_shape = slide.shapes.title
        title = title_shape.text_frame.text.strip().replace("\n", " ") if title_shape is not None and title_shape.has_text_frame else ""
        out.append(f"## 슬라이드 {i}" + (f" — {title}" if title else ""))
        body: list[str] = []
        _pptx_shapes(slide.shapes, images, body, title_shape)
        out += body
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip() if slide.notes_slide.notes_text_frame else ""
            if notes:
                out.append("> **발표자 메모**  \n> " + notes.replace("\n", "  \n> "))
        out.append("---")
    if out and out[-1] == "---":
        out.pop()
    return "\n\n".join(out).strip() + "\n"


# ---------- 엑셀 ----------
def _fmt_value(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if hasattr(v, "strftime"):
        s = v.strftime("%Y-%m-%d %H:%M:%S")
        return s[:-9] if s.endswith(" 00:00:00") else s
    return str(v)


def xlsx_to_md(src: Path, md: Path | None = None) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(str(src), read_only=True, data_only=True)  # 수식은 마지막으로 계산된 값
    out: list[str] = []
    try:
        for ws in wb.worksheets:
            out.append(f"## {ws.title}")
            rows: list[list[str]] = []
            cut = False
            for r in ws.iter_rows(values_only=True):
                if len(rows) >= MAX_ROWS:
                    cut = True
                    break
                rows.append([_fmt_value(v) for v in r[:MAX_COLS]])
            while rows and not any(rows[-1]):  # 끝의 빈 행
                rows.pop()
            if rows:  # 오른쪽 끝의 빈 열
                width = max((max((i + 1 for i, v in enumerate(r) if v), default=0) for r in rows), default=0)
                rows = [r[:width] for r in rows]
            if not rows or not any(any(r) for r in rows):
                out.append("*(빈 시트)*")
                continue
            out.append(table_md(rows))
            if cut:
                out.append(f"*(앞 {MAX_ROWS}행만 보입니다 — 전체는 원본 모양으로 보기나 엑셀에서)*")
    finally:
        wb.close()
    return "\n\n".join(out).strip() + "\n"


def convert(src: Path, md: Path | None = None) -> str:
    """Office 파일 한 개를 마크다운 글로. md(쓸 마크다운 파일)를 주면 그림을 그 옆 '이름_images'에 꺼낸다."""
    ext = src.suffix.lower()
    if ext == ".docx":
        return docx_to_md(src, md)
    if ext == ".pptx":
        return pptx_to_md(src, md)
    if ext in (".xlsx", ".xlsm"):
        return xlsx_to_md(src, md)
    raise ValueError(f"지원하지 않는 형식: {ext}")


# ---------- 원본 모양(선택): PC에 깔린 MS Office로 PDF를 만든다 ----------
_PS = {
    ".docx": "$a=New-Object -ComObject Word.Application;$a.Visible=$false;$a.DisplayAlerts=0;"
    "try{$d=$a.Documents.Open($src,$false,$true);$d.ExportAsFixedFormat($out,17);$d.Close(0)}finally{$a.Quit()}",
    ".pptx": "$a=New-Object -ComObject PowerPoint.Application;"
    "try{$p=$a.Presentations.Open($src,$true,$false,$false);$p.SaveAs($out,32);$p.Close()}finally{$a.Quit()}",
    ".xlsx": "$a=New-Object -ComObject Excel.Application;$a.Visible=$false;$a.DisplayAlerts=$false;"
    "try{$w=$a.Workbooks.Open($src,0,$true);$w.ExportAsFixedFormat(0,$out);$w.Close($false)}finally{$a.Quit()}",
}
_PS[".xlsm"] = _PS[".xlsx"]


def office_pdf(src: Path, out: Path, timeout: int = 120) -> None:
    """MS Office(COM)로 src를 PDF(out)로 내보낸다. Office가 없거나 실패하면 RuntimeError."""
    script = _PS.get(src.suffix.lower())
    if script is None:
        raise RuntimeError(f"지원하지 않는 형식: {src.suffix}")
    out.parent.mkdir(parents=True, exist_ok=True)
    # 경로는 작은따옴표 문자열로 넘긴다(작은따옴표는 두 번 써서 이스케이프)
    q = lambda p: "'" + str(p).replace("'", "''") + "'"  # noqa: E731
    cmd = f"$ErrorActionPreference='Stop';$src={q(src)};$out={q(out)};{script}"
    r = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
        capture_output=True, text=True, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if r.returncode != 0 or not out.exists():
        msg = (r.stderr or r.stdout or "").strip().splitlines()
        hint = msg[0] if msg else "알 수 없는 오류"
        if "80040154" in (r.stderr or "") or "ComObject" in (r.stderr or ""):
            hint = "MS Office(워드·파워포인트·엑셀)가 설치되어 있지 않은 것 같습니다"
        raise RuntimeError(hint)
