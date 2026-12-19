"""서식 버튼이 원본에 할 일. 모두 (바꿀 시작, 끝, 새 글, 새 선택 시작, 끝)을 돌려준다(위치는 파이썬 글자 단위)."""

from __future__ import annotations

import re

Edit = tuple[int, int, str, int, int]

_SPAN = r'<span style="font-size:\d+px">'
_SPAN_FULL = re.compile(_SPAN + r"(.*)</span>", re.S)
_SPAN_BEFORE = re.compile(_SPAN + r"$")
_HEADING = re.compile(r"^#{1,6}\s+")


def _star_ok(run_before: str, run_after: str, left: str) -> bool:
    """'*' 기울임을 '**' 굵게와 헷갈리지 않게: 마커 바깥에 별이 더 붙어 있으면 다른 서식이다."""
    if left != "*":
        return True
    return not (run_before.endswith("*") or run_after.startswith("*"))


def toggle_wrap(text: str, s: int, e: int, left: str, right: str | None = None) -> Edit:
    """선택한 글자를 left…right로 감싸거나, 이미 감싸져 있으면 벗긴다."""
    right = left if right is None else right
    sel = text[s:e]
    # 1) 선택 안에 마커까지 들어 있는 경우: **글자**
    if (
        len(sel) >= len(left) + len(right)
        and sel.startswith(left)
        and sel.endswith(right)
        and _star_ok(sel[len(left) : len(left) + 1], sel[len(sel) - len(right) - 1 : len(sel) - len(right)], left)
    ):
        inner = sel[len(left) : len(sel) - len(right)]
        return s, e, inner, s, s + len(inner)
    # 2) 선택 바로 바깥에 마커가 있는 경우: **[글자]**
    if (
        text[max(0, s - len(left)) : s] == left
        and text[e : e + len(right)] == right
        and _star_ok(text[max(0, s - len(left) - 1) : s - len(left)], text[e + len(right) : e + len(right) + 1], left)
    ):
        ns = s - len(left)
        return ns, e + len(right), sel, ns, ns + len(sel)
    # 3) 감싸기 (선택이 없으면 마커 사이에 커서)
    return s, e, left + sel + right, s + len(left), s + len(left) + len(sel)


def set_size(text: str, s: int, e: int, px: int | None) -> Edit:
    """글자 크기: <span style="font-size:Npx">로 감싼다. px=None이면 크기 지정을 없앤다(기본 크기)."""
    sel = text[s:e]
    open_tag = f'<span style="font-size:{px}px">' if px else ""
    close_tag = "</span>" if px else ""
    if m := _SPAN_FULL.fullmatch(sel):
        inner = m.group(1)
        rs, re_ = s, e
    elif (m := _SPAN_BEFORE.search(text, 0, s)) and text[e : e + 7] == "</span>":
        inner = sel
        rs, re_ = m.start(), e + 7
    else:
        if not px:
            return s, e, sel, s, e
        inner, rs, re_ = sel, s, e
    start = rs + len(open_tag)
    return rs, re_, open_tag + inner + close_tag, start, start + len(inner)


def set_heading(text: str, s: int, e: int, level: int) -> Edit:
    """선택이 걸친 줄마다 제목 단계(#×level)를 붙인다. level=0이면 본문으로 되돌린다."""
    ls = text.rfind("\n", 0, s) + 1
    end_ref = e - 1 if e > s and text[e - 1] == "\n" else e  # 다음 줄 맨 앞까지 잡힌 선택은 그 줄 제외
    le = text.find("\n", end_ref)
    le = len(text) if le == -1 else le
    lines = text[ls:le].split("\n")
    prefix = "#" * level + " " if level else ""
    new = "\n".join((prefix + _HEADING.sub("", ln)) if ln.strip() else ln for ln in lines)
    return ls, le, new, ls, ls + len(new)


def locate_in_source(text: str, line: int, end: int, sel: str, before: str) -> tuple[int, int] | None:
    """뷰어에서 선택한 글자를 원본에서 찾는다. line~end(다음 블록 시작 줄, -1이면 끝) 범위에서,
    블록 안 앞쪽에 같은 글자가 몇 번 나왔는지(before)로 몇 번째 것인지 고른다. 못 찾으면 None."""
    sel = sel.strip()
    if not sel:
        return None
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)
    if line >= len(starts):
        return None
    lo = starts[line]
    hi = starts[end] if 0 <= end < len(starts) else len(text)
    found, i = [], text.find(sel, lo, hi)
    while i != -1:
        found.append(i)
        i = text.find(sel, i + len(sel), hi)
    if not found:
        return None
    k = before.count(sel)
    s = found[k] if k < len(found) else found[0]
    return s, s + len(sel)


# Qt 문서 위치는 UTF-16 단위라 이모지 같은 글자에서 파이썬 위치와 어긋난다
def q_to_py(text: str, q: int) -> int:
    n = 0
    for i, ch in enumerate(text):
        if n >= q:
            return i
        n += 2 if ord(ch) > 0xFFFF else 1
    return len(text)


def py_to_q(text: str, i: int) -> int:
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in text[:i])


def insert_text(text: str, s: int, e: int, new: str) -> Edit:
    """선택한 글자를 new로 바꾸고(선택이 없으면 커서 자리에 끼우고) 커서는 그 뒤에 둔다."""
    end = s + len(new)
    return s, e, new, end, end


def blank(width: int, under: bool = True) -> str:
    """빈칸(전각 너비 width칸). 마크다운은 빈칸을 하나로 줄이므로 &emsp;로 적는다.
    under=True면 밑줄 친 빈칸(시험지의 '______' 같은 채워 넣을 칸)."""
    space = "&emsp;" * max(1, width)
    return f"<u>{space}</u>" if under else space


def find_all(text: str, query: str, case: bool = False, word: bool = False) -> list[tuple[int, int]]:
    """찾을 글자가 나오는 곳 [(시작, 끝)]. case=대소문자 구분, word=낱말 단위."""
    if not query:
        return []
    pat = re.escape(query)
    if word:
        pat = rf"(?<!\w){pat}(?!\w)"
    return [m.span() for m in re.finditer(pat, text, 0 if case else re.IGNORECASE)]


def next_match(spans: list[tuple[int, int]], pos: int, back: bool = False) -> int | None:
    """커서(pos) 다음(back이면 앞) 찾은 곳의 번호. 끝에 닿으면 처음(끝)으로 돌아간다."""
    if not spans:
        return None
    if back:
        before = [i for i, (s, _) in enumerate(spans) if s < pos]
        return before[-1] if before else len(spans) - 1
    after = [i for i, (s, _) in enumerate(spans) if s >= pos]
    return after[0] if after else 0



_COLOR_SPAN = r'<span style="color:#[0-9a-fA-F]{6}">'
_COLOR_FULL = re.compile(_COLOR_SPAN + r"(.*)</span>", re.S)
_COLOR_BEFORE = re.compile(_COLOR_SPAN + r"$")


def set_color(text: str, s: int, e: int, color: str | None) -> Edit:
    """글자색: <span style="color:#rrggbb">로 감싼다. 이미 색이 있으면 바꾸고, color=None이면 색 지정을 없앤다."""
    sel = text[s:e]
    open_tag = f'<span style="color:{color.lower()}">' if color else ""
    close_tag = "</span>" if color else ""
    if m := _COLOR_FULL.fullmatch(sel):
        inner, rs, re_ = m.group(1), s, e
    elif (m := _COLOR_BEFORE.search(text, 0, s)) and text[e : e + 7] == "</span>":
        inner, rs, re_ = sel, m.start(), e + 7
    else:
        if not color:
            return s, e, sel, s, e
        inner, rs, re_ = sel, s, e
    start = rs + len(open_tag)
    return rs, re_, open_tag + inner + close_tag, start, start + len(inner)


_ALIGN_OPEN = re.compile(r'<div align="(?:left|center|right)">\n\n$')
_ALIGN_CLOSE = "\n\n</div>"


def set_align(text: str, s: int, e: int, align: str) -> Edit:
    """선택이 걸친 줄(없으면 커서 줄)을 <div align="...">로 감싼다(안의 마크다운은 그대로 그려짐).
    이미 정렬로 감싸져 있으면 정렬만 바꾸고, align='left'면 감싼 것을 벗긴다(기본이 왼쪽)."""
    ls = text.rfind("\n", 0, s) + 1
    end_ref = e - 1 if e > s and text[e - 1] == "\n" else e
    le = text.find("\n", end_ref)
    le = len(text) if le == -1 else le
    body = text[ls:le]
    rs, re_ = ls, le
    if (m := _ALIGN_OPEN.search(text, 0, ls)) and text[le : le + len(_ALIGN_CLOSE)] == _ALIGN_CLOSE:
        rs, re_ = m.start(), le + len(_ALIGN_CLOSE)  # 이미 감싼 것 → 바꾸거나 벗긴다
    if align == "left":
        return rs, re_, body, rs, rs + len(body)
    open_tag = f'<div align="{align}">\n\n'
    new = open_tag + body + _ALIGN_CLOSE
    return rs, re_, new, rs + len(open_tag), rs + len(open_tag) + len(body)


def image_link(image: str, doc_dir: str | None) -> str:
    """그림 넣기: 문서 폴더 기준 상대 경로(같은 드라이브일 때), 아니면 C:/... 절대 경로로 ![이름](경로).
    (뷰어는 C:/... 경로를 file 주소로 바꿔 보여 준다. 한글이 %EA..로 바뀌지 않아 원본에서 읽기 쉽다)"""
    import os

    path = None
    if doc_dir:
        try:
            path = os.path.relpath(image, doc_dir)
        except ValueError:  # 드라이브가 다르면 상대 경로를 만들 수 없다
            path = None
    if path is None:
        path = os.path.abspath(image)
    path = path.replace("\\", "/")
    name = os.path.splitext(os.path.basename(image))[0].replace("[", "").replace("]", "")
    target = f"<{path}>" if any(c in path for c in " ()") else path  # 빈칸·괄호가 든 경로는 <...>로 감싼다
    return f"![{name}]({target})"


def _patch_core(core: str, md0: str, md1: str) -> str | None:
    """원본 블록(core)에 뷰어에서 바뀐 부분만 끼워 넣는다. md0 = 고치기 전 뷰어를 마크다운으로 옮긴 것, md1 = 고친 뒤.
    바뀐 가운데 토막을 앞뒤 문맥과 함께 원본에서 한 곳만 찾으면 그 자리만 바꾼다(원본의 표기·줄 모양 유지). 못 찾으면 None."""
    n0, n1 = len(md0), len(md1)
    p = 0
    while p < min(n0, n1) and md0[p] == md1[p]:
        p += 1
    s = 0
    while s < min(n0, n1) - p and md0[n0 - 1 - s] == md1[n1 - 1 - s]:
        s += 1
    old_mid, new_mid = md0[p : n0 - s], md1[p : n1 - s]
    for k in (24, 12, 6, 3):  # 문맥이 너무 짧으면 엉뚱한 자리와 맞을 수 있어 3글자 아래로는 내리지 않는다(블록 끝은 있는 만큼)
        left, right = md0[max(0, p - k) : p], md0[n0 - s : n0 - s + k]
        needle = left + old_mid + right
        if needle and core.count(needle) == 1:
            i = core.index(needle) + len(left)
            return core[:i] + new_mid + core[i + len(old_mid) :]
    # 문맥이 원본 표기와 달라 못 찾음(예: 원본 '* 목록' ↔ 뷰어 '- 목록'): 두 글을 글자 단위로 맞대어 바뀐 자리를 옮긴다
    import difflib

    sm = difflib.SequenceMatcher(None, md0, core, autojunk=False)
    if sm.ratio() < 0.6:  # 너무 다르면 엉뚱한 곳에 넣을 수 있다
        return None
    blocks = [b for b in sm.get_matching_blocks() if b.size]

    def to_core(i: int, prefer_end: bool) -> int | None:
        for a, b, size in blocks:
            if a < i < a + size or (a == i and not prefer_end) or (a + size == i and prefer_end):
                return b + (i - a)
        for a, b, size in blocks:  # 블록 경계(반대쪽)라도
            if a == i:
                return b
            if a + size == i:
                return b + size
        return None

    cs, ce = to_core(p, prefer_end=True), to_core(n0 - s, prefer_end=False)
    if cs is None or ce is None or cs > ce:
        return None
    if old_mid and core[cs:ce] != old_mid:  # 바꿀 토막이 원본과 글자까지 같을 때만
        return None
    return core[:cs] + new_mid + core[ce:]


def viewer_edit(text: str, start: int, nxt: int, md0: str, md1: str) -> tuple[int, int, str, int]:
    """뷰어에서 고친 블록을 원본에 반영할 자리. start~nxt(다음 블록 시작 줄, -1이면 끝) 줄을 바꾼다.
    돌려주는 것: (바꿀 시작 글자 위치, 끝 위치, 새 글, 늘어난 줄 수)."""
    lines = text.split("\n")
    total = len(lines)
    nxt = total if nxt < 0 or nxt > total else nxt
    start = max(0, min(start, nxt))
    s_char = sum(len(ln) + 1 for ln in lines[:start])
    e_char = len(text) if nxt >= total else sum(len(ln) + 1 for ln in lines[:nxt])
    segment = text[s_char:e_char]
    core = segment.rstrip("\n")
    tail = segment[len(core) :]
    if md0 == md1:
        return s_char, s_char, "", 0
    if core == md0:
        new_core = md1
    else:
        new_core = _patch_core(core, md0, md1)
        if new_core is None:  # 원본 표기와 너무 달라 자리를 못 찾음 → 이 블록만 뷰어 내용으로 다시 쓴다
            new_core = md1
    if nxt < total and tail == "\n" and new_core:  # 새 문단이 다음 블록과 붙어 한 문단이 되지 않게
        tail = "\n\n"
    repl = new_core + tail
    return s_char, e_char, repl, repl.count("\n") - segment.count("\n")


_IMAGE_MD = re.compile(r'!\[(?:[^\]\\]|\\.)*\]\((?:<[^>\n]*>|[^)\s]*)(?:\s+"[^"\n]*")?\s*\)|<img\b[^>]*>', re.I)


def remove_image(text: str, start: int, nxt: int, ordinal: int) -> tuple[str, str] | None:
    """start~nxt(다음 블록 시작 줄, -1이면 끝) 줄 안의 ordinal번째(0부터) 그림(![..](..) 또는 <img>)을 원본에서 뺀다.
    그 줄에 그림만 있었으면 줄도 지우고 빈 줄이 세 줄 이상 겹치지 않게 한다. 돌려주는 것: (새 글, 뺀 그림 글) / 못 찾으면 None."""
    lines = text.split("\n")
    total = len(lines)
    nxt = total if nxt < 0 or nxt > total else nxt
    s_char = sum(len(ln) + 1 for ln in lines[:start])
    e_char = len(text) if nxt >= total else sum(len(ln) + 1 for ln in lines[:nxt])
    found = list(_IMAGE_MD.finditer(text, s_char, e_char))
    if not (0 <= ordinal < len(found)):
        return None
    m = found[ordinal]
    a, b = m.span()
    ls = text.rfind("\n", 0, a) + 1
    le = text.find("\n", b)
    le = len(text) if le == -1 else le
    if not (text[ls:a] + text[b:le]).strip():  # 그 줄에 그림만 있었다 → 줄째 지운다
        a, b = ls, min(le + 1, len(text))
        # 지운 줄 앞뒤가 모두 빈 줄이면 빈 줄 하나만 남긴다(문서의 다른 곳 빈 줄은 건드리지 않음)
        if (ls == 0 or text[:ls].endswith("\n\n")) and text[b : b + 1] == "\n":
            b += 1
    return text[:a] + text[b:], m.group(0)


def image_target(md_image: str) -> str:
    """![..](경로 "제목") 또는 <img src="경로">에서 경로만."""
    m = re.match(r'!\[(?:[^\]\\]|\\.)*\]\((?:<([^>\n]*)>|([^)\s]*))', md_image)
    if m:
        return m.group(1) if m.group(1) is not None else m.group(2)
    m = re.search(r'src\s*=\s*["\']([^"\']*)["\']', md_image, re.I)
    return m.group(1) if m else ""


def insert_block(text: str, s: int, e: int, new: str) -> Edit:
    """그림처럼 한 덩어리로 들어갈 글: 앞뒤에 다른 글이 붙어 있으면 빈 줄로 띄워 자기 문단에 넣는다."""
    before, after = text[:s], text[e:]
    lead = "" if not before or before.endswith("\n\n") else ("\n" if before.endswith("\n") else "\n\n")
    trail = "" if not after or after.startswith("\n\n") else ("\n" if after.startswith("\n") else "\n\n")
    block = lead + new + trail
    end = s + len(lead) + len(new)
    return s, e, block, end, end


# 쪽 나눔: 인쇄·PDF에서 이 줄 뒤부터 새 쪽. 다른 마크다운 도구(Typora·VS Code 등)도 같은 표기를 알아듣는다.
PAGE_BREAK = '<div style="page-break-after: always"></div>'
PAGE_BREAK_RE = re.compile(
    r'^\s*<div\s+style="\s*(?:page-break-after\s*:\s*always|break-after\s*:\s*page)\s*;?\s*"\s*>\s*</div>\s*$', re.I
)


def insert_page_break(text: str, line: int) -> str:
    """line(0부터) 줄 앞에 쪽 나눔을 넣는다 — 그 줄부터 다음 쪽에서 시작. 앞뒤는 빈 줄로 띄운다."""
    lines = text.split("\n")
    line = max(0, min(line, len(lines)))
    new = [PAGE_BREAK, ""]
    if line > 0 and lines[line - 1].strip():
        new.insert(0, "")
    return "\n".join(lines[:line] + new + lines[line:])


def remove_page_break(text: str, line: int) -> str | None:
    """line 줄의 쪽 나눔을 뺀다(앞뒤 빈 줄이 겹치면 하나만 남김). 그 줄이 쪽 나눔이 아니면 None."""
    lines = text.split("\n")
    if not (0 <= line < len(lines)) or not PAGE_BREAK_RE.match(lines[line]):
        return None
    del lines[line]
    if line < len(lines) and not lines[line].strip() and (line == 0 or not lines[line - 1].strip()):
        del lines[line]
    return "\n".join(lines)
