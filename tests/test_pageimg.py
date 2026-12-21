import pymupdf
import pytest

from mdeditor import pageimg


@pytest.mark.parametrize(
    "text, want",
    [("", [1, 2, 3, 4, 5]), ("1, 3-5", [1, 3, 4, 5]), ("2,2,1-2", [2, 1]), (" 5 ", [5])],
)
def test_parse_pages(text, want):
    assert pageimg.parse_pages(text, 5) == want


@pytest.mark.parametrize("text", ["0", "6", "3-2", "a", "1-", "1,,2", "-3"])
def test_parse_pages_bad(text):
    assert pageimg.parse_pages(text, 5) is None


def test_save_pages(tmp_path):
    pdf = tmp_path / "a.pdf"
    with pymupdf.open() as doc:
        for _ in range(3):
            doc.new_page(width=595, height=842)  # A4 (pt)
        doc.save(pdf)
    assert pageimg.page_count(pdf) == 3
    outs = [tmp_path / "a-1.png", tmp_path / "a-3.png"]
    pageimg.save_pages(pdf, [1, 3], outs)
    pix = pymupdf.Pixmap(str(outs[1]))
    assert (pix.width, pix.height) == (1240, 1755)
    assert not (tmp_path / "a-2.png").exists()
