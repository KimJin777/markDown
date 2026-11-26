"""워드·파워포인트·엑셀 → 마크다운 (견본 파일을 테스트 안에서 만든다)."""

import base64
from pathlib import Path

import pytest

from mdeditor import office2md
from mdeditor.render import kind_of

# 1×1 빨간 점 PNG
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="
)


def test_kind_of_office():
    for name in ("a.docx", "a.pptx", "a.xlsx", "a.XLSM"):
        assert kind_of(Path(name)) == "office"


def test_table_md_pads_and_escapes():
    md = office2md.table_md([["이름", "값"], ["a|b", "1\n2", "넘침"]])
    lines = md.strip().splitlines()
    assert lines[0] == "| 이름 | 값 |  |"
    assert lines[1] == "|---|---|---|"
    assert lines[2] == "| a\\|b | 1<br>2 | 넘침 |"


def test_docx(tmp_path: Path):
    docx = pytest.importorskip("docx")
    d = docx.Document()
    d.add_heading("큰 제목", level=1)
    p = d.add_paragraph("본문 ")
    p.add_run("굵은 글").bold = True
    d.add_paragraph("첫째", style="List Bullet")
    d.add_paragraph("둘째", style="List Bullet")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "항목", "수량"
    t.cell(1, 0).text, t.cell(1, 1).text = "사과", "3"
    img = tmp_path / "dot.png"
    img.write_bytes(PNG)
    d.add_picture(str(img))
    src = tmp_path / "보고서.docx"
    d.save(src)

    text = office2md.convert(src)  # 그림 폴더 없이(보기만)
    assert "## 큰 제목" in text
    assert "본문 **굵은 글**" in text
    assert "- 첫째\n- 둘째" in text
    assert "| 항목 | 수량 |" in text and "| 사과 | 3 |" in text
    assert "![" not in text  # md를 안 주면 그림은 건너뛴다

    md = tmp_path / "보고서.md"
    text = office2md.convert(src, md)
    assert "](보고서_images/image001.png)" in text
    assert (tmp_path / "보고서_images" / "image001.png").read_bytes() == PNG


def test_pptx(tmp_path: Path):
    pptx = pytest.importorskip("pptx")
    from pptx.util import Inches

    prs = pptx.Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])  # 제목 + 내용
    s.shapes.title.text = "첫 장"
    body = s.placeholders[1].text_frame
    body.text = "요점 하나"
    body.add_paragraph().text = "요점 둘"
    s.notes_slide.notes_text_frame.text = "말할 것"
    s2 = prs.slides.add_slide(prs.slide_layouts[6])  # 빈 장
    img = tmp_path / "dot.png"
    img.write_bytes(PNG)
    s2.shapes.add_picture(str(img), Inches(1), Inches(1))
    tbl = s2.shapes.add_table(2, 2, Inches(1), Inches(3), Inches(4), Inches(1)).table
    tbl.cell(0, 0).text, tbl.cell(0, 1).text = "A", "B"
    tbl.cell(1, 0).text, tbl.cell(1, 1).text = "1", "2"
    src = tmp_path / "발표.pptx"
    prs.save(src)

    text = office2md.convert(src, tmp_path / "발표.md")
    assert "## 슬라이드 1 — 첫 장" in text
    assert "- 요점 하나\n- 요점 둘" in text
    assert "발표자 메모" in text and "말할 것" in text
    assert "## 슬라이드 2" in text
    assert "](발표_images/image001.png)" in text
    assert "| A | B |" in text and "| 1 | 2 |" in text


def test_xlsx(tmp_path: Path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "매출"
    ws.append(["월", "금액"])
    ws.append(["1월", 1000.0])
    ws.append(["2월", 2500])
    wb.create_sheet("빈 시트")
    big = wb.create_sheet("큰 시트")
    for i in range(10):
        big.append([i])
    src = tmp_path / "장부.xlsx"
    wb.save(src)

    monkeypatch.setattr(office2md, "MAX_ROWS", 5)
    text = office2md.convert(src)
    assert "## 매출" in text
    assert "| 월 | 금액 |" in text and "| 1월 | 1000 |" in text  # 1000.0 → 1000
    assert "## 빈 시트" in text and "*(빈 시트)*" in text
    assert "앞 5행만" in text


def test_unknown_suffix(tmp_path: Path):
    with pytest.raises(ValueError):
        office2md.convert(tmp_path / "a.doc")


def test_office_pdf_bad_suffix(tmp_path: Path):
    with pytest.raises(RuntimeError):
        office2md.office_pdf(tmp_path / "a.txt", tmp_path / "a.pdf")
