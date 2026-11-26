from mdeditor.fmt import py_to_q, q_to_py, set_heading, set_size, toggle_wrap


def apply(text, edit):
    s, e, new, ns, ne = edit
    out = text[:s] + new + text[e:]
    return out, out[ns:ne]


def test_wrap_and_unwrap_selection():
    t = "가 나다 라"
    out, sel = apply(t, toggle_wrap(t, 2, 4, "**"))
    assert out == "가 **나다** 라" and sel == "나다"
    # 바깥에 마커가 있으면 벗긴다(같은 버튼 다시 누르기)
    back, sel = apply(out, toggle_wrap(out, 4, 6, "**"))
    assert back == t and sel == "나다"
    # 마커까지 선택해도 벗긴다
    back, _ = apply(out, toggle_wrap(out, 2, 8, "**"))
    assert back == t


def test_italic_does_not_eat_bold():
    t = "**굵게**"
    out, _ = apply(t, toggle_wrap(t, 2, 4, "*"))
    assert out == "***굵게***"
    out, _ = apply(t, toggle_wrap(t, 0, 6, "*"))
    assert out == "***굵게***"


def test_no_selection_puts_cursor_between_markers():
    s, e, new, ns, ne = toggle_wrap("abc", 1, 1, "<u>", "</u>")
    assert new == "<u></u>" and ns == ne == 4


def test_underline_html():
    t = "밑줄"
    out, _ = apply(t, toggle_wrap(t, 0, 2, "<u>", "</u>"))
    assert out == "<u>밑줄</u>"
    back, _ = apply(out, toggle_wrap(out, 3, 5, "<u>", "</u>"))
    assert back == t


def test_size_wrap_change_and_remove():
    t = "크게"
    out, sel = apply(t, set_size(t, 0, 2, 24))
    assert out == '<span style="font-size:24px">크게</span>' and sel == "크게"
    i = out.index("크게")
    out2, _ = apply(out, set_size(out, i, i + 2, 14))  # 안쪽만 선택해도 크기만 바뀜
    assert out2 == '<span style="font-size:14px">크게</span>'
    back, _ = apply(out2, set_size(out2, 0, len(out2), None))  # 태그째 선택 후 기본 크기
    assert back == t


def test_heading_lines():
    t = "첫 줄\n## 둘째\n\n셋째"
    out, _ = apply(t, set_heading(t, 1, 8, 1))
    assert out == "# 첫 줄\n# 둘째\n\n셋째"
    back, _ = apply(out, set_heading(out, 0, 0, 0))
    assert back == "첫 줄\n# 둘째\n\n셋째"


def test_utf16_positions():
    t = "a😀b"
    assert py_to_q(t, 2) == 3 and q_to_py(t, 3) == 2


def test_locate_preview_selection_in_source():
    from mdeditor.fmt import locate_in_source

    t = "# 제목\n\n가나 **다라** 가나\n\n가나 끝"
    # 셋째 줄(2) 블록, 블록 안 두 번째 '가나'(앞쪽 글자에 '가나'가 한 번 있음)
    s, e = locate_in_source(t, 2, 4, "가나", "가나 다라 ")
    assert t[s:e] == "가나" and t[:s].count("가나") == 1
    # 굵게 안의 글자도 찾는다
    s, e = locate_in_source(t, 2, 4, "다라", "가나 ")
    assert t[s - 2 : e + 2] == "**다라**"
    # 범위 밖·없는 글자는 None
    assert locate_in_source(t, 2, 4, "끝", "") is None
    assert locate_in_source(t, 2, 4, "  ", "") is None


def test_set_color_wrap_change_remove():
    from mdeditor.fmt import set_color

    t = "가 나 다"
    rs, re_, new, a, b = set_color(t, 2, 3, "#CF222E")
    assert new == '<span style="color:#cf222e">나</span>'
    t2 = t[:rs] + new + t[re_:]
    s = t2.index("나")
    rs, re_, new, a, b = set_color(t2, s, s + 1, "#0969da")  # 이미 색이 있으면 바꾼다
    assert new == '<span style="color:#0969da">나</span>'
    t3 = t2[:rs] + new + t2[re_:]
    s = t3.index("나")
    rs, re_, new, a, b = set_color(t3, s, s + 1, None)  # 색 지우기
    assert t3[:rs] + new + t3[re_:] == t


def test_set_align_wrap_change_unwrap():
    from mdeditor.fmt import set_align

    t = "첫 줄\n가운데\n끝"
    s = t.index("가운데")
    rs, re_, new, a, b = set_align(t, s, s, "center")
    t2 = t[:rs] + new + t[re_:]
    assert t2 == '첫 줄\n<div align="center">\n\n가운데\n\n</div>\n끝'
    s = t2.index("가운데")
    rs, re_, new, a, b = set_align(t2, s, s + 3, "right")
    t3 = t2[:rs] + new + t2[re_:]
    assert '<div align="right">\n\n가운데\n\n</div>' in t3 and "center" not in t3
    s = t3.index("가운데")
    rs, re_, new, a, b = set_align(t3, s, s, "left")  # 왼쪽 = 감싼 것 벗기기
    assert t3[:rs] + new + t3[re_:] == t


def test_image_link():
    from mdeditor.fmt import image_link

    assert image_link(r"C:\docs\img\a b.png", r"C:\docs") == "![a b](<img/a b.png>)"
    assert image_link(r"C:\docs\pic.jpg", r"C:\docs") == "![pic](pic.jpg)"
    assert image_link(r"D:\x\pic.jpg", r"C:\docs") == "![pic](D:/x/pic.jpg)"
    assert image_link(r"D:\x\p q.jpg", None) == "![p q](<D:/x/p q.jpg>)"


def test_insert_block_own_paragraph():
    from mdeditor.fmt import insert_block

    t = "앞글뒤글"
    s, e, new, a, b = insert_block(t, 2, 2, "![g](g.png)")
    assert t[:s] + new + t[e:] == "앞글\n\n![g](g.png)\n\n뒤글"
    t2 = "![a](a.png)"
    s, e, new, a, b = insert_block(t2, len(t2), len(t2), "![b](b.png)")  # 끝에 이어 넣어도 붙지 않는다
    assert t2[:s] + new + t2[e:] == "![a](a.png)\n\n![b](b.png)"
    assert insert_block("", 0, 0, "x")[2] == "x"


def test_render_shows_file_and_drive_images():
    from mdeditor.render import render_body

    h = render_body("![a](file:///C:/dev/x%EA%B6%8C.png)")
    assert '<img src="file:///C:/dev/x%EA%B6%8C.png"' in h
    h = render_body("![b](<C:/dev/가 나.png>)")
    assert 'src="file:///C:/dev/' in h
    assert "<img" not in render_body("![c](javascript:alert(1))")


def _apply(text, start, nxt, md0, md1):
    from mdeditor.fmt import viewer_edit

    s, e, repl, delta = viewer_edit(text, start, nxt, md0, md1)
    new = text[:s] + repl + text[e:]
    return new, delta


def test_viewer_edit_plain_text_keeps_rest():
    t = "# 제목\n\n첫 문단 글\n\n둘째 문단\n"
    new, delta = _apply(t, 2, 4, "첫 문단 글", "첫 문단 고친 글")
    assert new == "# 제목\n\n첫 문단 고친 글\n\n둘째 문단\n" and delta == 0


def test_viewer_edit_keeps_source_markers():
    # 원본은 __굵게__·줄바꿈 문단 — 뷰어를 옮긴 md0는 **굵게**로 다르지만, 고친 곳만 끼워 넣어 원본 표기를 지킨다
    t = "앞 __굵게__ 글\n이어지는 줄 끝\n\n다음\n"
    new, _ = _apply(t, 0, 3, "앞 **굵게** 글\n이어지는 줄 끝", "앞 **굵게** 글\n이어지는 줄 끝!")
    assert new == "앞 __굵게__ 글\n이어지는 줄 끝!\n\n다음\n"


def test_viewer_edit_new_paragraph_and_last_block():
    t = "## 머리\n다음 문단"
    new, delta = _apply(t, 0, 1, "## 머리", "## 머리\n\n새 문단")
    assert new == "## 머리\n\n새 문단\n\n다음 문단" and delta == 3
    new, delta = _apply("a\n\nb", 2, -1, "b", "b 고침")
    assert new == "a\n\nb 고침" and delta == 0


def test_viewer_edit_fallback_rewrites_block():
    t = "* 하나\n* 둘\n\n끝\n"
    new, _ = _apply(t, 0, 3, "- 가\n- 나", "- 가\n- 나\n- 다")  # 원본에서 자리를 못 찾으면 이 블록만 다시 씀
    assert new == "- 가\n- 나\n- 다\n\n끝\n"


def test_viewer_edit_delete_block():
    t = "a\n\nb\n\nc\n"
    new, delta = _apply(t, 2, 4, "b", "")
    assert new == "a\n\n\n\nc\n" or new == "a\n\nc\n"


def test_viewer_edit_keeps_star_list_markers():
    t = "* 하나\n* 둘\n\n끝\n"
    new, _ = _apply(t, 0, 3, "- 하나\n- 둘", "- 하나\n- 둘셋")
    assert new == "* 하나\n* 둘셋\n\n끝\n"
    new, _ = _apply(t, 0, 3, "- 하나\n- 둘", "- 하나 고침\n- 둘")
    assert new == "* 하나 고침\n* 둘\n\n끝\n"


def test_remove_image_whole_line_and_inline():
    from mdeditor.fmt import image_target, remove_image

    t = "# 제목\n\n![가](a.png)\n\n글 ![나](<b c.png> \"제목\") 뒤\n\n끝\n"
    new, removed = remove_image(t, 2, 4, 0)
    assert removed == "![가](a.png)" and new == "# 제목\n\n글 ![나](<b c.png> \"제목\") 뒤\n\n끝\n"
    s = new.split("\n").index('글 ![나](<b c.png> "제목") 뒤')
    new2, removed2 = remove_image(new, s, s + 2, 0)
    assert new2 == "# 제목\n\n글  뒤\n\n끝\n" and image_target(removed2) == "b c.png"
    assert remove_image(t, 0, 1, 0) is None  # 그 블록에 그림 없음
    t3 = 'x\n\n<img src="p.png" width="50">\n\ny'
    new3, r3 = remove_image(t3, 2, 4, 0)
    assert new3 == "x\n\ny" and image_target(r3) == "p.png"


def test_remove_image_ordinal_in_block():
    from mdeditor.fmt import remove_image

    t = "![1](1.png) ![2](2.png)\n"
    new, removed = remove_image(t, 0, -1, 1)
    assert removed == "![2](2.png)" and new == "![1](1.png) \n"
