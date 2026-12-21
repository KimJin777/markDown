"""쪽을 그림(PNG)으로 — 기능 요청 #25. PDF의 고른 쪽을 쪽마다 PNG 한 장으로 저장한다."""

from pathlib import Path

DPI = 150  # A4 한 쪽이 약 1240×1755 픽셀


def parse_pages(text: str, count: int) -> list[int] | None:
    """'1, 3-5' → [1, 3, 4, 5]. 비우면 모든 쪽. 형식이 틀리거나 쪽 범위를 벗어나면 None."""
    text = text.replace(" ", "")
    if not text:
        return list(range(1, count + 1))
    pages: list[int] = []
    for part in text.split(","):
        a, sep, b = part.partition("-")
        if not a.isdigit() or (sep and not b.isdigit()):
            return None
        lo, hi = int(a), int(b) if sep else int(a)
        if not 1 <= lo <= hi <= count:
            return None
        pages += [p for p in range(lo, hi + 1) if p not in pages]
    return pages


def page_count(pdf: str | Path) -> int:
    import pymupdf

    with pymupdf.open(pdf) as doc:
        return doc.page_count


def save_pages(pdf: str | Path, pages: list[int], outs: list[Path]) -> None:
    """pages(1부터)의 쪽마다 outs의 같은 자리 경로에 PNG로 저장한다."""
    import pymupdf

    with pymupdf.open(pdf) as doc:
        for p, out in zip(pages, outs):
            doc[p - 1].get_pixmap(dpi=DPI).save(str(out))
