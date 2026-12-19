from mdeditor.app import PREVIEW_JS
from mdeditor.fmt import PAGE_BREAK, insert_page_break, remove_page_break
from mdeditor.render import print_document, render_body


def test_insert_before_line_with_blank_lines_around():
    t = "# 제목\n\n첫 문단\n둘째 줄\n\n## 다음 절\n본문"
    out = insert_page_break(t, 5)
    assert out == f"# 제목\n\n첫 문단\n둘째 줄\n\n{PAGE_BREAK}\n\n## 다음 절\n본문"
    # 앞이 바로 글이면 빈 줄을 하나 더 넣어 문단과 떨어뜨린다
    assert insert_page_break("가\n나", 1) == f"가\n\n{PAGE_BREAK}\n\n나"
    assert insert_page_break("가", 0) == f"{PAGE_BREAK}\n\n가"


def test_remove_restores_original():
    t = "# 제목\n\n첫 문단\n\n## 다음 절\n본문"
    out = insert_page_break(t, 4)
    assert remove_page_break(out, 4) == t
    assert remove_page_break(t, 4) is None  # 쪽 나눔이 아닌 줄은 건드리지 않는다
    assert remove_page_break('a\n\n<div style="break-after: page;"></div>\n\nb', 2) == "a\n\nb"


def test_render_marks_page_break_with_line():
    html = render_body(f"가\n\n{PAGE_BREAK}\n\n나")
    assert '<div class="page-break" data-line="2"></div>' in html
    assert "page-break-after: always" in print_document([("a.md", f"가\n\n{PAGE_BREAK}\n\n나", None)])


def test_viewer_edit_keeps_same_page_break_markup():
    assert PAGE_BREAK in PREVIEW_JS
