"""markDown 편집기 — [파일 탐색기 | 편집기 | 뷰어] 세 칸, 칸 사이 기둥으로 크기 조절."""

from __future__ import annotations

import difflib
import html
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from PySide6.QtCore import QFile, QFileSystemWatcher, QMarginsF, QPoint, QSettings, QStandardPaths, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QFont,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPageLayout,
    QPageSize,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextDocumentLayout,
    QPlainTextEdit,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTabWidget,
    QTextEdit,
    QToolBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mdeditor import __version__

# 뷰어가 본문을 갈아 끼울 때마다 버린 표·글이 GC가 돌 때까지 수백 MB씩 쌓인다(928KB CSV 한 번에 약 200MB).
# gc()를 쓸 수 있게 해 두고 큰 본문을 바꾼 뒤 바로 치운다(_send_body). 내장 Chrome이 켜지기 전에 넣어야 한다.
# 문서 속 스크립트가 gc()를 부르지 못하게 페이지 쪽 gc는 지우고(PREVIEW_JS 맨 앞), 따로 떨어진 세계(ApplicationWorld)에서만 부른다.
if "--expose-gc" not in os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""):
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "") + " --js-flags=--expose-gc").strip()
from mdeditor.fmt import (
    blank, find_all, image_link, image_target, insert_block, insert_page_break, insert_text, remove_image, remove_page_break, viewer_edit, locate_in_source, next_match, py_to_q, q_to_py, set_align, set_color, set_heading,
    set_size, toggle_wrap,
)
from mdeditor import autosave, changelog, fileassoc, hwp2md, icons, office2md, pageimg, pdf2md, shortcut, single, symbols, update
from mdeditor.render import IMAGE_SUFFIXES, kind_of, page, print_document, render_any, render_image

MD_SUFFIXES = {".md", ".markdown", ".mdown", ".txt", ".json", ".yaml", ".yml", ".csv", ".tsv", ".pdf", ".hwp", ".hwpx"} | IMAGE_SUFFIXES | office2md.SUFFIXES
MD_FILTER = (
    "읽을 수 있는 파일 (*.md *.markdown *.mdown *.txt *.json *.yaml *.yml *.csv *.tsv *.pdf *.hwp *.hwpx *.docx *.pptx *.xlsx *.xlsm "
    "*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg);;마크다운 (*.md *.markdown *.mdown);;텍스트 (*.txt);;JSON (*.json);;"
    "YAML (*.yaml *.yml);;CSV (*.csv *.tsv);;PDF (*.pdf);;HWP (*.hwp *.hwpx);;워드·파워포인트·엑셀 (*.docx *.pptx *.xlsx *.xlsm);;그림 (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg);;모든 파일 (*)"
)
SAVE_FILTER = "마크다운 (*.md *.markdown *.mdown);;텍스트 (*.txt);;JSON (*.json);;YAML (*.yaml *.yml);;CSV (*.csv *.tsv);;모든 파일 (*)"
ICON = Path(__file__).with_name("icon.ico")

# 파일 목록 정렬: (설정값, 메뉴 글자)
SORT_MODES = [("added", "올린 순서"), ("name", "이름"), ("kind", "종류(확장자)"), ("folder", "폴더(경로)"), ("mtime", "고친 시각(최근 먼저)")]

# 뷰어 껍데기 페이지: 본문만 갈아 끼워 깜박임·스크롤 튐을 막는다
# 원시 문자열(r): 안의 자바스크립트 역슬래시 이스케이프를 파이썬이 바꾸지 않게
PREVIEW_JS = r"""
<style>
#toc { display: none; position: fixed; top: 0; left: 0; bottom: 0; width: 240px; overflow-y: auto;
       padding: 14px 10px 30px 14px; box-sizing: border-box; background: #f6f8fa; border-right: 4px solid #d0d7de;
       font-size: 14px; line-height: 1.45; }
#toc .toc-title { font-weight: 600; color: #59636e; font-size: 12px; margin-bottom: 8px; }
#toc a { display: block; color: #0969da; padding: 4px 4px; border-radius: 4px; text-decoration: none; cursor: pointer; }
#toc a:hover { background: #e7ecf0; }
#toc a.on { background: #ddf4ff; font-weight: 600; }
#toc .lv1 { font-weight: 600; } #toc .lv2 { padding-left: 14px; } #toc .lv3 { padding-left: 28px; }
#toc .lv4, #toc .lv5, #toc .lv6 { padding-left: 42px; font-size: 13px; }
#toc .empty { color: #8c959f; }
body.toc-on #toc { display: block; }
body.toc-on #content { margin-left: 250px; }
#content img { cursor: zoom-in; }
body.edit-on #content { outline: none; caret-color: #0969da; }
body.edit-on #content img { cursor: default; }
body.edit-on #content > *:not(.a4-line):not(.a4-title):hover { box-shadow: -10px 0 0 #fff, -12px 0 0 #d0d7de; }
body.edit-on #content pre.mermaid { opacity: .85; cursor: not-allowed; }
#content .md-changed { color: #0550ae; background: #ddf4ff; box-shadow: -8px 0 0 #ddf4ff, -11px 0 0 #0969da; }
#content .md-changed .md-changed { box-shadow: none; }
/* A4 쪽 선: 본문 폭을 인쇄 폭(A4 − 좌우 여백)으로 맞추고 여백은 흰 테두리로, 쪽이 끝나는 곳에 점선 */
body.a4-on { background: #e9ecef; padding: calc(15mm + 12px); }
body.a4-on #content { width: 180mm; position: relative; background: #fff;
                      box-shadow: 0 0 0 15mm #fff, 0 0 0 calc(15mm + 1px) #c8ccd0; }
body.a4-on.toc-on #content { margin-left: calc(250px + 15mm); }
body.a4-on pre { white-space: pre-wrap; }
.a4-line { position: absolute; left: -15mm; right: -15mm; height: 0; border-top: 2px dashed #e5534b;
           pointer-events: none; user-select: none; z-index: 5; }
.a4-line span { position: absolute; right: 4px; top: -18px; font-size: 11px; line-height: 16px; color: #cf222e;
                background: #fff; padding: 0 4px; }
/* 고칠 수 있는 문서: 빨간 쪽 선을 위로 끌어 놓으면 그 문단 앞에 쪽 나눔, 파란 쪽 나눔 선은 두 번 눌러 지움 */
.a4-line.grab { pointer-events: auto; cursor: ns-resize; }
.a4-line.grab::before { content: ''; position: absolute; left: 0; right: 0; top: -6px; height: 12px; }
.a4-line.dragging { border-top-color: #0969da; }
.a4-line.dragging span { color: #0969da; }
.a4-line.a4-break { border-top: 2px solid #0969da; }
.a4-line.a4-break span { color: #0969da; }
.a4-line.a4-break.grab { cursor: pointer; }
#content .break-target { box-shadow: 0 -3px 0 #0969da; }
body.a4-on .page-break { border: 0; margin: 0; }
body.a4-on .page-break::after { display: none; }
#slides { display: none; position: fixed; inset: 0; z-index: 1000; background: #111; color: #e6edf3;
          flex-direction: column; user-select: none; }
body.slides-on #slides { display: flex; }
body.slides-on { overflow: hidden; }
#slides .s-stage { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; padding: 16px; position: relative; }
#slides .s-stage img { max-width: 100%; max-height: 100%; object-fit: contain; background: #fff; box-shadow: 0 2px 16px #000a; }
#slides .s-nav { position: absolute; top: 0; bottom: 0; width: 30%; cursor: pointer; display: flex; align-items: center;
                 font-size: 44px; color: #fff0; transition: color .15s; }
#slides .s-nav:hover { color: #fffa; }
#slides .s-prev { left: 0; padding-left: 18px; } #slides .s-next { right: 0; justify-content: flex-end; padding-right: 18px; }
#slides .s-bar { display: flex; gap: 14px; align-items: baseline; padding: 8px 16px 10px; background: #000; font-size: 14px; }
#slides .s-count { font-weight: 600; white-space: nowrap; }
#slides .s-cap { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
#slides .s-sec { color: #9198a1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 35%; }
#slides .s-help { color: #6e7681; white-space: nowrap; font-size: 12px; }
#slides .s-close { cursor: pointer; padding: 0 4px; font-size: 18px; } #slides .s-close:hover { color: #fff; }
</style>
<nav id="toc"></nav>
<div id="slides">
  <div class="s-stage"><img alt=""><div class="s-nav s-prev">‹</div><div class="s-nav s-next">›</div></div>
  <div class="s-bar"><span class="s-count"></span><span class="s-cap"></span><span class="s-sec"></span>
    <span class="s-help">← → 넘기기 · Esc 닫기 · F11 전체 화면</span><span class="s-close" title="닫기 (Esc)">✕</span></div>
</div>
<script>
window.gc = undefined;  // (지울 수 없는 속성이라 덮어씀) 문서 속 스크립트(<img onerror> 등)가 gc를 부르지 못하게. 치우기는 프로그램이 따로 떨어진 세계에서 한다
let quietUntil = 0;  // 프로그램이 움직인 스크롤은 편집기로 되돌려 보내지 않는다(서로 밀고 당기기 방지)
const hush = () => { quietUntil = Date.now() + 200; };
const blocks = () => Array.from(document.querySelectorAll('#content [data-line]'))
  .map(el => ({ n: +el.dataset.line, y: el.getBoundingClientRect().top + window.scrollY }));
let totalLines = 1;  // 원본 줄 수(줄 표시가 없는 보기에서 비율 스크롤에 씀)
function setContent(html, lines, changed, y) {
  hush(); totalLines = lines || 1; document.getElementById('content').innerHTML = html; buildToc(); markChanged(changed || []);
  if (y !== null && y !== undefined) window.scrollTo(0, y);  // 다른 문서로 옮겨 왔으면 그 문서에서 읽던 위치(처음이면 맨 위)
  renderMermaid();
  if (slidesOn()) { slides = contentImages(); if (slides.length) showSlide(Math.min(si, slides.length - 1)); else closeSlides(); }
  guideH = -1; drawGuide(); applyEditable(); lastSnap = null;
}
let mermaidRound = 0;
async function renderMermaid() {
  const round = ++mermaidRound;
  const nodes = document.querySelectorAll('#content .mermaid');
  nodes.forEach(n => { if (n.dataset.src === undefined) n.dataset.src = n.textContent.replace(/\n$/, ''); });
  if (!nodes.length || typeof mermaid === 'undefined') return;
  try { await mermaid.run({nodes: nodes, suppressErrors: true}); }
  catch (e) { console.error(e); }
  if (round === mermaidRound) { guideH = -1; drawGuide(); }
}
// A4 쪽 선: 인쇄는 쪽마다 A4 높이 − 위아래 여백(297 − 30 = 267mm)씩 담는다. 인쇄처럼 맨 위에 파일 이름 줄도 넣는다.
// 그림·표 줄은 쪽 사이에서 잘리지 않고 다음 쪽으로 넘어가므로 실제 쪽 나눔은 선보다 조금 앞설 수 있다.
const PAGE_H = 267 * 96 / 25.4;  // mm → CSS px
// 쪽 나눔(.page-break)이 있으면 그 뒤 글은 다음 쪽에서 시작하고, 거기서부터 다시 267mm씩 센다.
let guideOn = false, guideTitle = '', guideH = -1, guideGrab = false;
function setGuide(on, title, grab) {
  guideOn = on; guideTitle = title || ''; guideGrab = !!grab;
  document.body.classList.toggle('a4-on', on); guideH = -1; drawGuide();
}
function drawGuide() {
  const c = document.getElementById('content');
  c.querySelectorAll(':scope > .a4-line, :scope > .a4-title').forEach(e => e.remove());
  c.querySelectorAll(':scope > .page-break').forEach(e => { e.style.height = ''; });
  if (!guideOn) return;
  const t = document.createElement('div'); t.className = 'file-title a4-title'; t.textContent = guideTitle; c.prepend(t);
  // 쪽 나눔 뒤 남는 자리는 빈 여백으로 채워, 다음 글이 인쇄처럼 다음 쪽 첫머리에 보이게 한다
  const breaks = Array.from(c.querySelectorAll(':scope > .page-break'));
  breaks.forEach(e => { e.style.height = '0px'; });
  const add = (y, k, cls, tip) => {
    const ln = document.createElement('div'); ln.className = 'a4-line' + cls + (guideGrab ? ' grab' : ''); ln.style.top = y + 'px';
    ln.innerHTML = `<span>${k}쪽 끝${cls ? '(쪽 나눔)' : ''} · ${k + 1}쪽 시작</span>`;
    if (guideGrab) ln.title = tip;
    c.appendChild(ln); return ln;
  };
  let y = 0, b = 0;
  for (let k = 1; ; k++) {
    while (b < breaks.length && breaks[b].offsetTop <= y + 1) b++;  // 쪽 첫머리의 쪽 나눔은 빈 쪽을 만들지 않는다
    if (b < breaks.length && breaks[b].offsetTop <= y + PAGE_H) {
      const br = breaks[b++];
      br.style.height = (y + PAGE_H - br.offsetTop) + 'px';
      const ln = add(y + PAGE_H, k, ' a4-break', '쪽 나눔 — 두 번 누르면 지웁니다(되돌리기 Ctrl+Z)');
      ln.ondblclick = e => { e.preventDefault(); if (guideGrab) console.log('__mdunbreak__ ' + br.dataset.line); };
      y += PAGE_H;
    } else if (y + PAGE_H < c.scrollHeight) {
      const ln = add(y + PAGE_H, k, '', '위로 끌어 문단 앞에 놓으면 그 문단부터 다음 쪽에서 시작합니다(남는 자리는 여백)');
      ln.dataset.start = y;
      ln.onmousedown = e => startBreakDrag(e, ln);
      y += PAGE_H;
    } else break;
  }
  guideH = c.scrollHeight;
}
// 빨간 쪽 선 끌기: 그 쪽 안의 문단 첫머리에 붙어 움직이고, 놓으면 그 문단 앞에 쪽 나눔을 넣는다(원본에 반영)
let breakDrag = null;
function startBreakDrag(e, ln) {
  if (!guideGrab || e.button !== 0) return;
  e.preventDefault();
  breakDrag = { ln, start: +ln.dataset.start, end: parseFloat(ln.style.top), target: null };
  ln.classList.add('dragging');
}
document.addEventListener('mousemove', e => {
  if (!breakDrag) return;
  const d = breakDrag, c = document.getElementById('content');
  if (e.clientY < 30) window.scrollBy(0, -20); else if (e.clientY > window.innerHeight - 30) window.scrollBy(0, 20);
  const y = e.clientY - c.getBoundingClientRect().top;
  let best = null, bd = Infinity;
  if (y < d.end) for (const el of c.children) {
    if (!el.dataset || el.dataset.line === undefined || el.classList.contains('page-break')) continue;
    if (el.offsetTop <= d.start + 1 || el.offsetTop >= d.end) continue;
    const dist = Math.abs(el.offsetTop - y);
    if (dist < bd) { bd = dist; best = el; }
  }
  if (d.target) d.target.classList.remove('break-target');
  d.target = best;
  if (best) best.classList.add('break-target');
  d.ln.style.top = (best ? best.offsetTop : d.end) + 'px';
});
document.addEventListener('mouseup', () => {
  if (!breakDrag) return;
  const d = breakDrag; breakDrag = null;
  d.ln.classList.remove('dragging');
  if (d.target) { d.target.classList.remove('break-target'); console.log('__mdbreak__ ' + d.target.dataset.line); }
  else d.ln.style.top = d.end + 'px';  // 놓을 문단이 없으면 제자리
});
new ResizeObserver(() => {  // 그림이 늦게 뜨거나 창 크기가 바뀌면 다시 그린다
  if (guideOn && document.getElementById('content').scrollHeight !== guideH) drawGuide();
}).observe(document.getElementById('content'));
// 새로 불러와 바뀐 줄이 든 블록을 파란색으로(그 줄을 품은 가장 안쪽 블록 = 줄 번호가 그 줄 이하인 마지막 블록)
function markChanged(changed) {
  if (!changed.length) return;
  const els = Array.from(document.querySelectorAll('#content [data-line]'));
  for (const c of changed) {
    let hit = null;
    for (const el of els) if (+el.dataset.line <= c) hit = el;
    if (hit) hit.classList.add('md-changed');
  }
}
// 그림 슬라이드: 본문의 그림만 모아 한 장씩 크게 본다(그림을 누르면 그 그림부터)
let slides = [], si = 0, wheelAt = 0;
const S = document.getElementById('slides');
const contentImages = () => Array.from(document.querySelectorAll('#content img'));
const slidesOn = () => document.body.classList.contains('slides-on');
function openSlides(start) {  // 그림 개수를 돌려준다(0이면 열지 않음)
  slides = contentImages();
  if (!slides.length) return 0;
  document.body.classList.add('slides-on');
  showSlide(Math.max(0, Math.min(start || 0, slides.length - 1)));
  return slides.length;
}
function closeSlides() { document.body.classList.remove('slides-on'); }
function showSlide(i) {
  si = (i + slides.length) % slides.length;  // 끝에서 넘기면 처음으로
  const im = slides[si];
  S.querySelector('.s-stage img').src = im.currentSrc || im.src;
  S.querySelector('.s-count').textContent = (si + 1) + ' / ' + slides.length;
  S.querySelector('.s-cap').textContent = im.alt || im.title || '';
  let sec = '';  // 그림이 들어 있는 절 제목
  heads.forEach(h => { if (h.compareDocumentPosition(im) & Node.DOCUMENT_POSITION_FOLLOWING) sec = h.textContent; });
  S.querySelector('.s-sec').textContent = sec ? '§ ' + sec : '';
}
S.querySelector('.s-prev').onclick = () => showSlide(si - 1);
S.querySelector('.s-next').onclick = () => showSlide(si + 1);
S.querySelector('.s-close').onclick = closeSlides;
S.addEventListener('wheel', e => {
  e.preventDefault();
  if (Date.now() - wheelAt < 250) return;  // 휠 한 번에 한 장
  wheelAt = Date.now();
  showSlide(si + (e.deltaY > 0 ? 1 : -1));
}, { passive: false });
document.addEventListener('click', e => {
  if (editOn) return;  // 뷰어 편집 중에는 그림을 눌러도 슬라이드를 열지 않는다
  const im = e.target.closest && e.target.closest('#content img');
  if (!im) return;
  e.preventDefault();  // 그림에 걸린 링크로 가지 않는다
  openSlides(contentImages().indexOf(im));
}, true);
document.addEventListener('keydown', e => {
  if (!slidesOn()) {
    if (e.key === 'Escape') console.log('__mdesc__');  // 전체 화면이면 끈다
    return;
  }
  const go = { ArrowRight: 1, ArrowDown: 1, PageDown: 1, ' ': 1, ArrowLeft: -1, ArrowUp: -1, PageUp: -1 }[e.key];
  if (go) showSlide(si + go);
  else if (e.key === 'Home') showSlide(0);
  else if (e.key === 'End') showSlide(slides.length - 1);
  else if (e.key === 'Escape') closeSlides();
  else return;
  e.preventDefault();
});
// 목차: 본문 제목(h1~h6)으로 왼쪽 목록을 만들고, 누르면 그 제목으로 이동(동시보기면 원본도 따라감)
let heads = [];
function buildToc() {
  heads = Array.from(document.querySelectorAll('#content h1, #content h2, #content h3, #content h4, #content h5, #content h6'));
  const toc = document.getElementById('toc');
  const top = Math.min(...heads.map(h => +h.tagName[1]), 6);
  toc.innerHTML = '<div class="toc-title">목차</div>' + (heads.length ? '' : '<div class="empty">제목(#)이 없습니다</div>');
  heads.forEach(h => {
    const a = document.createElement('a');
    a.className = 'lv' + (+h.tagName[1] - top + 1);
    a.textContent = h.textContent;
    a.title = h.textContent;
    a.onclick = () => window.scrollTo(0, h.getBoundingClientRect().top + window.scrollY - 8);
    toc.appendChild(a);
  });
  markToc();
}
function markToc() {  // 지금 보고 있는 절을 목차에서 표시
  const links = document.querySelectorAll('#toc a');
  let cur = -1;
  heads.forEach((h, i) => { if (h.getBoundingClientRect().top <= 40) cur = i; });
  links.forEach((a, i) => a.classList.toggle('on', i === cur));
  if (cur >= 0 && document.body.classList.contains('toc-on')) links[cur].scrollIntoView({ block: 'nearest' });
}
function setToc(on) { document.body.classList.toggle('toc-on', on); }
window.addEventListener('scroll', markToc);
function scrollToLine(line, atEnd) {
  hush();
  if (atEnd) { window.scrollTo(0, document.body.scrollHeight); return; }
  const bs = blocks();
  if (!bs.length) {  // JSON·YAML처럼 줄 표시가 없는 보기: 문서 길이 비율로 맞춘다
    const room = document.body.scrollHeight - window.innerHeight;
    window.scrollTo(0, totalLines > 1 ? room * line / (totalLines - 1) : 0);
    return;
  }
  if (line <= 0) { window.scrollTo(0, 0); return; }
  let prev = null, next = null;
  for (const b of bs) { if (b.n <= line) prev = b; else { next = b; break; } }
  let y = prev ? prev.y : 0;
  if (prev && next && next.n > prev.n) y += (next.y - prev.y) * (line - prev.n) / (next.n - prev.n);
  window.scrollTo(0, Math.max(0, y - 8));
}
function topLine() {
  const bs = blocks(), y = window.scrollY + 8;
  if (!bs.length) {
    const room = document.body.scrollHeight - window.innerHeight;
    return room > 0 ? (totalLines - 1) * window.scrollY / room : 0;
  }
  let prev = null, next = null;
  for (const b of bs) { if (b.y <= y) prev = b; else { next = b; break; } }
  if (!prev) return 0;
  if (next && next.y > prev.y) return prev.n + (next.n - prev.n) * (y - prev.y) / (next.y - prev.y);
  return prev.n;
}
// 뷰어에서 선택한 글자 → 원본을 찾을 단서(블록 시작 줄, 다음 블록 줄, 선택 글자, 블록 안에서 앞쪽 글자)
function selectionInfo() {
  const s = window.getSelection();
  if (!s || s.isCollapsed || !s.rangeCount) return '';
  const r = s.getRangeAt(0);
  let el = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
  const blk = el && el.closest('#content [data-line]');
  if (!blk) return '';
  const n = +blk.dataset.line;
  const later = blocks().map(b => b.n).filter(m => m > n);
  const pre = document.createRange();
  pre.selectNodeContents(blk);
  pre.setEnd(r.startContainer, r.startOffset);
  return JSON.stringify({ line: n, end: later.length ? Math.min(...later) : -1, text: s.toString(), before: pre.toString() });
}
let yPending = false;  // 문서마다 읽던 위치를 기억하도록 뷰어 스크롤 위치를 알린다
window.addEventListener('scroll', () => {
  if (yPending) return;
  yPending = true;
  setTimeout(() => { yPending = false; console.log('__mdy__ ' + window.scrollY); }, 150);
});

// ---------- 뷰어에서 편집: 고친 블록만 마크다운으로 옮겨 원본에 보낸다 ----------
// 블록 = data-line(원본 시작 줄)이 붙은 #content 바로 아래 요소 + 그 뒤에 새로 생긴(줄 번호 없는) 요소들.
// 고치기 직전(beforeinput) 그 블록을 마크다운으로 옮겨 두고(md0), 잠시 뒤 고친 모습(md1)과 함께 보낸다.
// 원본은 md0→md1에서 바뀐 곳만 끼워 넣는다(원본 표기 유지). 원본이 반영하고 줄 수가 바뀌면 editApplied가 뒤 블록 번호를 민다.
let editOn = false;
const C = () => document.getElementById('content');
function applyEditable() {
  const c = C();
  c.contentEditable = editOn ? 'true' : 'false';
  c.querySelectorAll('pre.mermaid, .page-break, .a4-line, .a4-title').forEach(e => e.contentEditable = 'false');
  document.body.classList.toggle('edit-on', editOn);
}
// 뷰어에서 Ctrl+Z / Ctrl+Y(Ctrl+Shift+Z): 브라우저 자체 되돌리기 대신 원본의 되돌리기를 쓴다(원본·뷰어 이력이 하나)
document.addEventListener('keydown', e => {
  if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
  const k = (e.key || '').toLowerCase();
  const undo = k === 'z' && !e.shiftKey, redo = k === 'y' || (k === 'z' && e.shiftKey);
  if (!undo && !redo) return;
  e.preventDefault(); e.stopPropagation();
  requestHistory(undo ? 'undo' : 'redo');
}, true);
// 아직 원본에 보내지 않은 뷰어 수정이 있으면 먼저 보내고(반영까지 기다린 뒤) 되돌리기를 요청한다
function requestHistory(kind) {
  clearTimeout(editTimer);
  const go = () => {
    if (awaiting) { setTimeout(go, 30); return; }
    if (pendingEdits.size) { flushEdits(); setTimeout(go, 30); return; }
    console.log('__md' + kind + '__');
  };
  go();
}
// 오른쪽 클릭한 자리의 그림: 그 블록의 줄 범위와 블록 안 몇 번째 그림인지
function imageAt(x, y) {
  const el = document.elementFromPoint(x, y);
  const im = el && el.closest && el.closest('#content img');
  if (!im) return '';
  const ts = tops(), i = ts.indexOf(topOf(im));
  if (i < 0) return '';
  let h = i; while (h > 0 && !hasLine(ts[h])) h--;
  let k = i + 1; while (k < ts.length && !hasLine(ts[k])) k++;
  const imgs = ts.slice(h, k).flatMap(e => e.tagName === 'IMG' ? [e] : Array.from(e.querySelectorAll('img')));
  return JSON.stringify({ start: hasLine(ts[h]) ? +ts[h].dataset.line : 0, next: k < ts.length ? +ts[k].dataset.line : -1,
                          ordinal: imgs.indexOf(im), src: im.dataset.mdSrc || '', alt: im.getAttribute('alt') || '' });
}
function setEditable(on) { editOn = !!on; applyEditable(); if (!editOn) { pendingEdits.clear(); clearTimeout(editTimer); } }
const MD_ESC = /([\\`*_\[\]<])/g;
const escText = t => t.replace(/\u00a0/g, ' ').replace(MD_ESC, '\\$1');
const mdUrl = u => (/[\s()]/.test(u) ? '<' + u + '>' : u);
function inl(node) { let o = ''; node.childNodes.forEach(n => { o += inlNode(n); }); return o; }
function inlNode(n) {
  if (n.nodeType === 3) return escText(n.nodeValue);
  if (n.nodeType !== 1) return '';
  const t = n.tagName.toLowerCase();
  if (t === 'code') return '`' + n.textContent + '`';
  if (t === 'img') return '![' + (n.getAttribute('alt') || '') + '](' + mdUrl(n.dataset.mdSrc ?? n.getAttribute('src') ?? '') + ')';
  if (t === 'br') return '  \n';
  if (t === 'input') return n.type === 'checkbox' ? (n.checked ? '[x] ' : '[ ] ') : '';
  const c = inl(n);
  switch (t) {
    case 'strong': case 'b': return c.trim() ? '**' + c + '**' : c;
    case 'em': case 'i': return c.trim() ? '*' + c + '*' : c;
    case 'u': return '<u>' + c + '</u>';
    case 's': case 'del': case 'strike': return c.trim() ? '~~' + c + '~~' : c;
    case 'a': return '[' + c + '](' + mdUrl(n.dataset.mdHref ?? n.getAttribute('href') ?? '') + ')';
    case 'span': return n.getAttribute('style') ? '<span style="' + n.getAttribute('style') + '">' + c + '</span>' : c;
    case 'sup': case 'sub': case 'mark': case 'kbd': return '<' + t + '>' + c + '</' + t + '>';
    case 'div': case 'p': return c + '\n';
    default: return c;
  }
}
function listMd(el, indent) {
  const ordered = el.tagName === 'OL';
  let n = +(el.getAttribute('start') || 1);
  const out = [];
  for (const li of el.children) {
    if (li.tagName !== 'LI') continue;
    const marker = ordered ? (n++) + '. ' : '- ', sub = indent + ' '.repeat(marker.length);
    let head = '';
    const subs = [];
    li.childNodes.forEach(c => {
      if (c.nodeType === 1 && (c.tagName === 'UL' || c.tagName === 'OL')) subs.push(listMd(c, sub));
      else if (c.nodeType === 1 && c.tagName === 'P') head += (head ? '\n\n' : '') + inl(c).trim();
      else head += inlNode(c);
    });
    out.push(indent + marker + head.trim().replace(/\n/g, '\n' + sub));
    out.push(...subs);
  }
  return out.join('\n');
}
function tableMd(t) {
  const rows = Array.from(t.rows).map(r => Array.from(r.cells).map(c => inl(c).trim().replace(/ *\n/g, '<br>').replace(/\|/g, '\\|')));
  if (!rows.length) return '';
  const w = Math.max(...rows.map(r => r.length));
  rows.forEach(r => { while (r.length < w) r.push(''); });
  const al = Array.from(t.rows[0].cells).map(c => c.style.textAlign || c.getAttribute('align') || '');
  while (al.length < w) al.push('');
  const sep = al.map(a => a === 'center' ? ':---:' : a === 'right' ? '---:' : a === 'left' ? ':---' : '---');
  const line = r => '| ' + r.join(' | ') + ' |';
  return [line(rows[0]), line(sep), ...rows.slice(1).map(line)].join('\n');
}
const PAGE_BREAK_MD = '<div style="page-break-after: always"></div>';  // fmt.PAGE_BREAK와 같게
function blockMd(el) {
  const t = el.tagName.toLowerCase();
  if (/^h[1-6]$/.test(t)) { const x = inl(el).trim(); return x ? '#'.repeat(+t[1]) + ' ' + x : ''; }
  if (t === 'p') return inl(el).trim();
  if (t === 'ul' || t === 'ol') return listMd(el, '');
  if (t === 'blockquote') return blocksMd(Array.from(el.children)).split('\n').map(l => l ? '> ' + l : '>').join('\n');
  if (t === 'pre') {
    if (el.classList.contains('mermaid')) return '```mermaid\n' + (el.dataset.src || '') + '\n```';
    const code = el.querySelector('code'), m = code && code.className.match(/language-(\S+)/);
    return '```' + (m ? m[1] : '') + '\n' + (code || el).textContent.replace(/\n$/, '') + '\n```';
  }
  if (t === 'table') return tableMd(el);
  if (t === 'hr') return '---';
  if (el.classList.contains('page-break')) return PAGE_BREAK_MD;
  if (t === 'div' && el.getAttribute('align')) return '<div align="' + el.getAttribute('align') + '">\n\n' + blocksMd(Array.from(el.children)) + '\n\n</div>';
  if (t === 'div' || t === 'span' || t === 'br') return inl(el).trim();  // 줄을 바꾸면 크롬이 만드는 요소
  return el.outerHTML;
}
function blocksMd(els) { return els.map(blockMd).filter(x => x).join('\n\n'); }
const tops = () => Array.from(C().children).filter(e => !e.classList.contains('a4-line') && !e.classList.contains('a4-title'));
const hasLine = e => e && e.dataset && e.dataset.line !== undefined;
function topOf(node) {
  const c = C();
  let el = node && (node.nodeType === 1 ? node : node.parentElement);
  while (el && el.parentElement !== c) el = el.parentElement;
  return el && el !== c ? el : null;
}
// 선택(또는 커서)이 걸친 블록들: {start, next, prev(앞 블록 요소), els}
function editRange() {
  const sel = window.getSelection(), ts = tops();
  if (!sel || !sel.rangeCount || !ts.length) return null;
  let a = ts.indexOf(topOf(sel.anchorNode)), b = ts.indexOf(topOf(sel.focusNode));
  if (a < 0 && b < 0) return null;
  if (a < 0) a = b; if (b < 0) b = a;
  let h = Math.min(a, b), e = Math.max(a, b) + 1;
  while (h > 0 && !hasLine(ts[h])) h--;
  while (e < ts.length && !hasLine(ts[e])) e++;
  return { start: hasLine(ts[h]) ? +ts[h].dataset.line : 0, next: e < ts.length ? +ts[e].dataset.line : -1,
           prev: h > 0 ? ts[h - 1] : null, els: ts.slice(h, e) };
}
// prev 다음부터 줄 번호가 next인 블록 앞까지(머리 블록이 지워졌어도 그 자리를 찾는다)
function regionEls(prev, next) {
  const ts = tops(), out = [];
  let i = prev ? ts.indexOf(prev) + 1 : 0;
  if (prev && i === 0) return null;  // 앞 블록마저 사라졌다
  for (; i < ts.length; i++) {
    if (next >= 0 && hasLine(ts[i]) && +ts[i].dataset.line >= next) break;
    out.push(ts[i]);
  }
  return out;
}
const pendingEdits = new Map();  // start → {start, next, prev, md0}
let editTimer = null, awaiting = false;
// 고치기 직전 모습을 잡아 둔다. 보통은 beforeinput에서, beforeinput이 없는 입력(붙여 넣기·일부 입력기)은
// 커서가 블록에 들어올 때(selectionchange) 잡아 둔 모습(lastSnap)을 쓴다.
let lastSnap = null;
function snap() {
  const r = editRange();
  if (!r) return;
  const old = pendingEdits.get(r.start);
  if (old) { old.next = r.next < 0 || old.next < 0 ? -1 : Math.max(old.next, r.next); return; }
  pendingEdits.set(r.start, { start: r.start, next: r.next, prev: r.prev, md0: blocksMd(r.els) });
}
document.addEventListener('beforeinput', () => { if (editOn) snap(); }, true);
document.addEventListener('selectionchange', () => {
  if (!editOn) return;
  const r = editRange();
  if (!r || pendingEdits.has(r.start) || (lastSnap && lastSnap.start === r.start && lastSnap.next === r.next)) return;
  lastSnap = { start: r.start, next: r.next, prev: r.prev, md0: blocksMd(r.els) };
});
function scheduleFlush() { clearTimeout(editTimer); editTimer = setTimeout(flushEdits, 300); }
document.addEventListener('input', () => {
  if (!editOn) return;
  const r = editRange();
  if (r && !pendingEdits.has(r.start) && lastSnap && lastSnap.start === r.start) pendingEdits.set(r.start, lastSnap);
  lastSnap = null;
  scheduleFlush();
}, true);
// 할 일 목록 체크 칸: 편집 상태(contenteditable)에서는 브라우저가 체크 칸을 눌러도 바꾸지 않아 직접 바꾼다
const isBox = t => editOn && t && t.tagName === 'INPUT' && t.type === 'checkbox';
document.addEventListener('mousedown', e => {
  if (!isBox(e.target)) return;
  e.preventDefault();
  const el = topOf(e.target), ts = tops(), i = ts.indexOf(el);
  if (i < 0) return;
  let h = i; while (h > 0 && !hasLine(ts[h])) h--;
  let k = i + 1; while (k < ts.length && !hasLine(ts[k])) k++;
  const start = hasLine(ts[h]) ? +ts[h].dataset.line : 0;
  if (!pendingEdits.has(start))
    pendingEdits.set(start, { start, next: k < ts.length ? +ts[k].dataset.line : -1, prev: h > 0 ? ts[h - 1] : null, md0: blocksMd(ts.slice(h, k)) });
  e.target.checked = !e.target.checked;
  scheduleFlush();
}, true);
document.addEventListener('click', e => { if (isBox(e.target)) e.preventDefault(); }, true);  // 브라우저 기본 토글은 막는다(mousedown에서 바꿈)
document.addEventListener('paste', e => {  // 붙여 넣기는 글자만(다른 곳의 서식이 원본을 어지럽히지 않게)
  if (!editOn) return;
  e.preventDefault();
  snap();
  document.execCommand('insertText', false, (e.clipboardData || window.clipboardData).getData('text/plain'));
}, true);
function flushEdits() {
  if (awaiting) { scheduleFlush(); return; }  // 앞 수정의 줄 번호 반영을 기다린다
  const first = pendingEdits.values().next().value;
  if (!first) return;
  pendingEdits.delete(first.start);
  const els = regionEls(first.prev, first.next);
  if (els === null) { console.log('__mdeditlost__'); return; }
  const md1 = blocksMd(els);
  if (md1 === first.md0) { if (pendingEdits.size) scheduleFlush(); return; }
  awaiting = true;
  console.log('__mdedit__ ' + JSON.stringify({ start: first.start, next: first.next, md0: first.md0, md1 }));
}
// 뷰어를 새로 만들기 전: 아직 원본에 보내지 않은 수정을 다 보내고(반영까지 기다린 뒤) 지금 스크롤 위치를 알린다
function prepareRecycle() {
  clearTimeout(editTimer);
  const go = () => {
    if (awaiting) { setTimeout(go, 30); return; }
    if (pendingEdits.size) { flushEdits(); setTimeout(go, 30); return; }
    console.log('__mdrecycle__ ' + window.scrollY);
  };
  go();
}
// 원본이 반영됨: next 줄부터 뒤 블록 번호를 delta만큼 민다
function editApplied(start, next, delta) {
  awaiting = false;
  lastSnap = null;  // 줄 번호가 밀렸을 수 있다
  if (delta && next >= 0) {
    C().querySelectorAll('[data-line]').forEach(e => { const n = +e.dataset.line; if (n >= next) e.dataset.line = n + delta; });
    for (const p of pendingEdits.values()) { if (p.next >= next) p.next += delta; if (p.start >= next) p.start += delta; }
    const re = new Map(); for (const p of pendingEdits.values()) re.set(p.start, p); pendingEdits.clear(); re.forEach((v, k) => pendingEdits.set(k, v));
  }
  totalLines += delta;
  if (pendingEdits.size) scheduleFlush();
}
let pending = false;
window.addEventListener('scroll', () => {
  if (Date.now() < quietUntil || pending) return;
  pending = true;
  requestAnimationFrame(() => {
    pending = false;
    const atEnd = window.scrollY > 0 && window.innerHeight + window.scrollY >= document.body.scrollHeight - 2;
    console.log('__mdscroll__ ' + topLine() + ' ' + atEnd);
  });
});
</script>
"""


_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def pdf_names(docs: list, folder: Path) -> list[str]:
    """문서마다 '원래 파일 이름.pdf'. 이름이 겹치면 ' (2)'를 붙인다."""
    used: set[str] = set()
    out = []
    for d in docs:
        stem = _BAD_CHARS.sub("_", d.path.stem if d.path else d.name).strip() or "문서"
        name, n = f"{stem}.pdf", 2
        while name.lower() in used:
            name, n = f"{stem} ({n}).pdf", n + 1
        used.add(name.lower())
        out.append(str(folder / name))
    return out


def pdf_jobs_each(docs: list, fallback: Path) -> list[tuple]:
    """[(문서, 쓸 PDF 경로)] — 파일마다 그 파일이 있는 폴더에 저장. 저장하지 않은 새 문서는 fallback 폴더로."""
    groups: dict[Path, list] = {}
    for d in docs:
        groups.setdefault(d.path.parent if d.path else fallback, []).append(d)
    out: list[tuple] = []
    for folder, ds in groups.items():
        out += list(zip(ds, pdf_names(ds, folder)))
    return out


def _natural(text: str) -> list:
    """'문서2'가 '문서10'보다 앞에 오도록 숫자는 수로 비교한다."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", text.casefold()) if t]


def _mtime(doc) -> float:
    try:
        return doc.path.stat().st_mtime if doc.path else float("inf")  # 새 문서는 '가장 최근'
    except OSError:
        return 0.0


def sort_docs(docs: list, mode: str, reverse: bool = False) -> list:
    """파일 목록 정렬 순서. docs는 올린 순서. 같은 값끼리는 올린 순서를 지킨다."""
    keys = {
        "name": lambda d: _natural(d.name),
        "kind": lambda d: (_natural(d.path.suffix if d.path else ".md"), _natural(d.name)),
        "folder": lambda d: (_natural(str(d.path.parent)) if d.path else [], _natural(d.name)),
        "mtime": lambda d: -_mtime(d),
    }
    if mode not in keys:
        return list(reversed(docs)) if reverse else list(docs)
    return sorted(docs, key=keys[mode], reverse=reverse)


def changed_lines(old: str, new: str) -> list[int]:
    """새로 불러온 글에서 바뀌거나 새로 생긴 줄 번호(0부터). 지워지기만 한 줄은 보이지 않으니 빠진다."""
    ops = difflib.SequenceMatcher(None, old.split("\n"), new.split("\n"), autojunk=False).get_opcodes()
    return [j for tag, _i1, _i2, j1, j2 in ops if tag in ("replace", "insert") for j in range(j1, j2)]


REPO_URL = "https://github.com/KimJin777/markDown"


def feature_request_url(version: str) -> str:
    """GitHub '새 이슈' 쓰기 화면 주소(제목·본문 틀·버전을 미리 채움)."""
    from urllib.parse import urlencode

    body = (
        "## 원하는 기능\n\n\n## 어떤 때 쓰려고 하나요\n\n\n"
        f"---\nmdEditor v{version} · Windows {sys.getwindowsversion().build if sys.platform == 'win32' else ''}\n"
    )
    return f"{REPO_URL}/issues/new?" + urlencode({"title": "[기능 요청] ", "body": body, "labels": "enhancement"})


def paths_from_text(text: str) -> list[str]:
    """붙여 넣은 글에서 파일·폴더 경로를 뽑는다. 한 줄에 하나, 앞뒤 따옴표·<>와 file:/// 주소를 받는다."""
    out = []
    for line in text.splitlines():
        p = line.strip().strip("\"'").strip("<>").strip()
        if p.lower().startswith("file:"):
            p = QUrl(p).toLocalFile()
        if p:
            out.append(p)
    return out


def add_root(roots: list[Path], folder: Path) -> list[Path]:
    """폴더 올리기로 생긴 트리 뿌리 목록. 이미 올린 폴더 안이면 그대로, 새 폴더가 올린 폴더들을 품으면 하나로 합친다."""
    if any(folder.is_relative_to(r) for r in roots):
        return roots
    return [r for r in roots if not r.is_relative_to(folder)] + [folder]


def tree_of(docs: list, roots: list[Path], mode: str, reverse: bool = False) -> list:
    """파일 목록 트리. 항목은 ('dir', 폴더 경로, [자식...]) 또는 ('doc', 문서).
    올린 폴더(roots) 안의 파일은 하위 폴더 모양 그대로, 낱개로 올린 파일은 맨 위 칸에 둔다.
    한 칸 안에서는 폴더가 먼저(이름순), 파일은 정렬 기준대로."""
    top: list = []
    dirs: dict[Path, list] = {}

    def children_of(path: Path, root: Path) -> list:
        if path not in dirs:
            dirs[path] = []
            (top if path == root else children_of(path.parent, root)).append(("dir", path, dirs[path]))
        return dirs[path]

    for d in sort_docs(docs, mode, reverse):
        root = next((r for r in roots if d.path and d.path.is_relative_to(r)), None)
        (children_of(d.path.parent, root) if root else top).append(("doc", d))

    def arrange(items: list) -> None:
        folders = sorted((i for i in items if i[0] == "dir"), key=lambda i: _natural(i[1].name or str(i[1])))
        for f in folders:
            arrange(f[2])
        items[:] = folders + [i for i in items if i[0] == "doc"]

    arrange(top)
    return top


def file_stamp(path: Path | None) -> tuple[float, int] | None:
    """(고친 시각, 크기) — 다른 프로그램이 파일을 바꿨는지 알아보는 데 쓴다."""
    try:
        st = path.stat()
        return st.st_mtime, st.st_size
    except (OSError, AttributeError):
        return None


def read_text(path: Path) -> tuple[str, str, str]:
    """(본문, 인코딩, 줄바꿈). 본문의 줄바꿈은 \\n으로 통일한다 — 편집기가 \\n만 쓰므로,
    그대로 두면 Windows(CRLF) 파일이 열자마자 '수정됨'으로 잡힌다. 저장할 때 원래 줄바꿈으로 되돌린다."""
    raw = path.read_bytes()
    try:
        text, enc = raw.decode("utf-8-sig"), "UTF-8"
    except UnicodeDecodeError:
        text, enc = raw.decode("cp949", errors="replace"), "CP949"  # 예전 한글 메모장 파일
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n").replace("\r", "\n"), enc, newline


@dataclass
class Doc:
    path: Path | None
    untitled_no: int = 0
    qdoc: QTextDocument = field(default_factory=QTextDocument)
    saved_text: str = ""
    encoding: str = "UTF-8"  # 읽은 인코딩(표시용). 저장은 항상 UTF-8
    newline: str = "\n"
    stamp: tuple[float, int] | None = None  # 마지막으로 읽거나 쓴 때의 (고친 시각, 크기)
    changed_outside: bool = False  # 다른 프로그램이 파일을 바꿈 → [새로 불러오기](F5)를 기다리는 중
    changed_lines: list[int] = field(default_factory=list)  # 새로 불러와서 바뀐 줄(파란색) — 여기서 고치면 지운다
    reloaded: bool = False  # 바뀐 파일을 새로 불러왔고 아직 [검토완료] 전 → 목록에 ↻(파란색)
    base_override: Path | None = None  # 상대 경로 그림의 기준 폴더(HWP·Office: 임시 폴더에 꺼낸 그림을 가리킴)
    office_pdf: Path | None = None  # Office 원본 모양 보기: MS Office로 만든 PDF(임시 폴더)
    view_y: float = 0.0  # 뷰어에서 읽던 위치(px) — 다른 문서를 보다 돌아오면 여기로
    editor_y: int = 0  # 원본 창에서 읽던 위치(스크롤 값)

    @property
    def name(self) -> str:
        return self.path.name if self.path else f"새 문서 {self.untitled_no}"

    @property
    def kind(self) -> str:
        """'md' | 'txt' | 'json' | 'yaml' | 'csv' | 'tsv' | 'pdf' — 뷰어가 어떻게 보여 줄지."""
        return kind_of(self.path)

    @property
    def is_pdf(self) -> bool:
        """PDF: 뷰어에서 보기만 한다(원본 편집·저장 없음)."""
        return self.kind == "pdf"

    @property
    def is_image(self) -> bool:
        """그림 파일(.png .jpg 등): 뷰어에서 보기만 한다."""
        return self.kind == "image"

    @property
    def view_only(self) -> bool:
        """보기만 하는 파일(PDF·그림·HWP·Office): 원본 편집·저장 없음."""
        return self.kind in ("pdf", "image", "hwp", "office")

    @property
    def is_text(self) -> bool:
        """일반 텍스트 파일(.txt): 원본 창에만 보이고, 저장하면 같은 이름의 .md가 된다."""
        return self.kind == "txt"

    @property
    def base_dir(self) -> Path | None:
        return self.base_override or (self.path.parent if self.path else None)

    @property
    def dirty(self) -> bool:
        return self.qdoc.toPlainText() != self.saved_text


RENDER_BG_CHARS = 50_000  # 이보다 큰 문서는 화면 밖 스레드에서 HTML을 만든다(타자가 덜 막히게)


def render_delay(chars: int) -> int:
    """타자를 멈춘 뒤 뷰어를 다시 그리기까지 기다리는 시간(ms). 문서가 클수록 더 미룬다."""
    # 50만 자 넘는 문서는 뷰어가 본문을 한 번 갈아 끼우는 데만 0.5~0.8초 걸린다(928KB CSV 측정) → 더 길게 기다린다
    return 150 if chars < 50_000 else 300 if chars < 200_000 else 600 if chars < 500_000 else 1500


PREVIEW_MEM_LIMIT_MB = 2048  # 뷰어 프로세스가 이보다 커지면 뷰어 페이지를 새로 만들어 비운다


def process_private_mb(pid: int) -> int:
    """Windows 프로세스의 전용 메모리(MB). 알 수 없으면 0."""
    if sys.platform != "win32" or not pid:
        return 0
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (n, ctypes.c_size_t)
            for n in ("Peak", "WorkingSet", "QPP", "QP", "QNPP", "QNP", "Pagefile", "PeakPagefile", "Private")
        ]

    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return 0
    try:
        c = Counters()
        c.cb = ctypes.sizeof(c)
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb)
        return c.Private >> 20 if ok else 0
    finally:
        ctypes.windll.kernel32.CloseHandle(h)


class RenderWorker(QThread):
    """큰 문서의 본문 HTML을 화면 밖 스레드에서 만든다(만드는 동안 타자·스크롤이 덜 막힘)."""

    done = Signal(int, str)  # (요청 번호, 본문 HTML)

    def __init__(self, seq: int, text: str, base_dir: Path | None, kind: str, parent=None) -> None:
        super().__init__(parent)
        self.seq, self.text, self.base_dir, self.kind = seq, text, base_dir, kind

    def run(self) -> None:
        self.done.emit(self.seq, render_any(self.text, self.base_dir, self.kind))


class PdfToMdWorker(QThread):
    """PDF·HWP를 마크다운으로 바꾸는 일을 화면 밖 스레드에서 한다(쪽이 많으면 몇 초 걸림)."""

    converted = Signal(object, object, object)  # (원본 경로, 쓸 .md 경로, 마크다운 글 또는 오류)

    def __init__(self, jobs: list[tuple[Path, Path]], parent=None) -> None:
        super().__init__(parent)
        self.jobs = jobs  # (원본, 쓸 .md) — 그림은 .md 옆 '이름_images' 폴더로

    def run(self) -> None:
        for src, out in self.jobs:
            convert = {"hwp": hwp2md.convert, "office": office2md.convert}.get(kind_of(src), pdf2md.convert)
            try:
                self.converted.emit(src, out, convert(src, out))
            except Exception as e:  # noqa: BLE001 — 깨진 파일·암호 문서 등: 그 파일만 건너뛰고 알려 준다
                self.converted.emit(src, out, e)


class OfficePdfWorker(QThread):
    """Office 원본 모양 보기: MS Office로 PDF를 만드는 일을 화면 밖에서 한다(Office가 뜨는 데 몇 초 걸림)."""

    done = Signal(object, object, object)  # (원본 경로, PDF 경로, 오류 글 또는 None)

    def __init__(self, src: Path, out: Path, parent=None) -> None:
        super().__init__(parent)
        self.src, self.out = src, out

    def run(self) -> None:
        try:
            office2md.office_pdf(self.src, self.out)
            self.done.emit(self.src, self.out, None)
        except Exception as e:  # noqa: BLE001 — Office 없음·시간 초과·암호 문서 등
            self.done.emit(self.src, self.out, str(e) or e.__class__.__name__)


class AiWorker(QThread):
    """AI로 다듬기(#12): Claude에 보내고 받는 일을 화면 밖에서 한다(몇 초~몇십 초)."""

    done = Signal(object, object)  # (다듬은 글 또는 None, 오류 글 또는 None)

    def __init__(self, key: str, text: str, ask: str, parent=None) -> None:
        super().__init__(parent)
        self.key, self.text, self.ask = key, text, ask

    def run(self) -> None:
        from mdeditor import ai  # anthropic은 무거워 쓸 때만 불러온다(프로그램 시작이 느려지지 않게)

        try:
            self.done.emit(ai.polish(self.key, self.text, self.ask), None)
        except ai.AiError as e:
            self.done.emit(None, str(e))
        except Exception as e:  # noqa: BLE001 — 예상 못 한 오류도 창에 알린다
            self.done.emit(None, str(e) or e.__class__.__name__)


class FileList(QTreeWidget):
    """올린 파일 목록(트리). 폴더로 올리면 하위 폴더 모양 그대로 보인다. 체크한 파일을 한꺼번에 인쇄한다.
    파일·폴더를 끌어다 놓을 수 있다. 폴더를 체크하면 그 안의 파일이 모두 체크된다."""

    filesDropped = Signal(list)
    pasted = Signal()  # Ctrl+V: 복사한 파일·경로를 연다

    def __init__(self) -> None:
        super().__init__()
        self.setHeaderHidden(True)
        self.setColumnCount(1)
        self.setIndentation(14)
        self.setAcceptDrops(True)
        self.setDragDropMode(QTreeWidget.DragDropMode.DropOnly)
        self.setToolTip(
            "파일·폴더를 여기로 끌어다 놓으면 올라갑니다(폴더는 하위 폴더까지 트리로).\n"
            "복사한 파일이나 경로는 여기서 Ctrl+V로 붙여 넣으면 열립니다.\n"
            "체크한 파일은 한꺼번에 인쇄됩니다. 폴더를 체크하면 안의 파일이 모두 체크됩니다."
        )

    def leaves(self) -> list[QTreeWidgetItem]:
        """파일 칸(폴더 칸 빼고)을 보이는 순서대로."""
        out: list[QTreeWidgetItem] = []

        def walk(item: QTreeWidgetItem) -> None:
            if item.data(0, Qt.ItemDataRole.UserRole) is not None:
                out.append(item)
            for i in range(item.childCount()):
                walk(item.child(i))

        walk(self.invisibleRootItem())
        return out

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.matches(QKeySequence.StandardKey.Paste):
            self.pasted.emit()
        else:
            super().keyPressEvent(e)

    def dragEnterEvent(self, e) -> None:  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e) -> None:  # noqa: N802
        if e.mimeData().hasUrls():
            self.filesDropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
            e.acceptProposedAction()
        else:
            super().dropEvent(e)


class Editor(QPlainTextEdit):
    def __init__(self) -> None:
        super().__init__()
        font = QFont("Consolas", 11)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.setFont(font)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)

    def top_line(self) -> int:
        return self.cursorForPosition(QPoint(0, 0)).blockNumber()

    def at_end(self) -> bool:
        bar = self.verticalScrollBar()
        return bar.maximum() > 0 and bar.value() >= bar.maximum()


class PreviewPage(QWebEnginePage):
    """뷰어 안 링크: 마크다운 파일이면 편집기로 열고, 그 밖은 기본 브라우저로 연다."""

    openMarkdown = Signal(str)
    scrolled = Signal(float, bool)  # 뷰어를 사람이 스크롤함: (원본 줄 번호, 맨 끝인지)
    escPressed = Signal()  # 그림 슬라이드가 닫혀 있을 때 뷰어에서 Esc
    yChanged = Signal(float)  # 뷰어 스크롤 위치(px) — 문서마다 읽던 위치를 기억
    edited = Signal(dict)  # 뷰어에서 고친 블록 {start, next, md0, md1}
    editLost = Signal()  # 고친 자리를 잃음(앞뒤 블록이 함께 지워짐) → 원본에서 다시 그린다
    history = Signal(str)  # 뷰어에서 Ctrl+Z / Ctrl+Y → 'undo' | 'redo'
    recycleReady = Signal(float)  # 새로 만들 준비 끝(뷰어 수정을 다 보냄): 그때의 스크롤 위치(px)
    pageBreak = Signal(int, bool)  # A4 쪽 선: (원본 줄 번호, True=그 줄 앞에 쪽 나눔 넣기 / False=그 줄의 쪽 나눔 빼기)

    def javaScriptConsoleMessage(self, level, message: str, line: int, source: str) -> None:  # noqa: N802
        if message.startswith("__mdscroll__ "):
            _, ln, at_end = message.split()
            self.scrolled.emit(float(ln), at_end == "true")
        elif message.startswith("__mdedit__ "):
            try:
                self.edited.emit(json.loads(message[len("__mdedit__ ") :]))
            except ValueError:
                pass
        elif message in ("__mdundo__", "__mdredo__"):
            self.history.emit(message[4:-2])
        elif message == "__mdeditlost__":
            self.editLost.emit()
        elif message.startswith("__mdrecycle__ "):
            self.recycleReady.emit(float(message.split()[1]))
        elif message.startswith("__mdy__ "):
            self.yChanged.emit(float(message.split()[1]))
        elif message == "__mdesc__":
            self.escPressed.emit()
        elif message.startswith(("__mdbreak__ ", "__mdunbreak__ ")):
            kind, line = message.split()
            self.pageBreak.emit(int(line), kind == "__mdbreak__")

    def acceptNavigationRequest(self, url: QUrl, nav_type, is_main_frame: bool) -> bool:  # noqa: N802
        if nav_type != QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            return True
        if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in MD_SUFFIXES:
            self.openMarkdown.emit(url.toLocalFile())
        elif url.hasFragment() and url.adjusted(QUrl.UrlFormattingOption.RemoveFragment) == self.url().adjusted(
            QUrl.UrlFormattingOption.RemoveFragment
        ):
            self.runJavaScript(
                f"var e=document.getElementById({json.dumps(url.fragment())});if(e)e.scrollIntoView();"
            )
        else:
            QDesktopServices.openUrl(url)
        return False


class SymbolDialog(QDialog):
    """특수기호 창: 누르면 커서 자리에 들어가고 창은 열려 있다(여러 개를 잇달아 넣기)."""

    COLS = 12

    def __init__(self, on_pick, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("특수기호 넣기")
        tabs = QTabWidget()
        font = QFont("Malgun Gothic", 14)
        for name, chars in symbols.GROUPS:
            tab = QWidget()
            grid = QGridLayout(tab)
            grid.setSpacing(2)
            for i, ch in enumerate(chars):
                b = QToolButton()
                b.setText(ch)
                b.setFont(font)
                b.setFixedSize(38, 38)
                b.setToolTip(f"{ch}  U+{ord(ch):04X}")
                b.clicked.connect(lambda _c=False, c=ch: on_pick(c))
                grid.addWidget(b, i // self.COLS, i % self.COLS)
            grid.setRowStretch(grid.rowCount(), 1)
            tabs.addTab(tab, name)
        box = QVBoxLayout(self)
        box.addWidget(tabs)
        box.addWidget(QLabel("누르면 원본의 커서 자리에 들어갑니다. 창은 닫을 때까지 열려 있습니다."))
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.close)
        box.addWidget(close)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings = QSettings("markDown", "mdeditor")
        self.docs: list[Doc] = []
        self.current: Doc | None = None
        self.untitled_count = 0
        self._preview_ready = False
        self._recycling = False  # 뷰어를 새로 만들려고 뷰어 수정을 보내는 중
        self._pdf2md: PdfToMdWorker | None = None  # PDF→마크다운 바꾸는 중인 일
        self._print_jobs: list[QWebEngineView] = []  # 인쇄·PDF가 끝날 때까지 살려 둘 화면 밖 뷰
        self._from_preview = False  # 뷰어 스크롤을 편집기에 옮기는 중(되돌려 보내지 않음)
        self._last_pane = "editor"  # 서식 버튼이 쓸 선택: 마지막으로 누른 칸(편집기/뷰어)
        self._symbols: SymbolDialog | None = None  # 특수기호 창(한 번 만들어 두고 다시 씀)
        QApplication.instance().focusChanged.connect(self._on_focus_changed)

        # 동시보기: 켜면 편집기·뷰어 어느 쪽을 스크롤해도 다른 쪽이 같은 위치로 따라온다
        self.sync_action = QAction("동시보기", self, checkable=True)
        self.sync_action.setToolTip("켜면 원본과 뷰어가 함께 스크롤됩니다 (Ctrl+Shift+L)")
        self.sync_action.setShortcut("Ctrl+Shift+L")
        self.sync_action.setChecked(self.settings.value("syncScroll", True, type=bool))
        self.sync_action.toggled.connect(self._on_sync_toggled)

        # 목차: 뷰어 왼쪽에 제목 목록(누르면 그 절로 이동)
        self.toc_action = QAction("목차", self, checkable=True)
        self.toc_action.setToolTip("뷰어 왼쪽에 목차를 보이거나 숨깁니다 (Ctrl+Shift+T)")
        self.toc_action.setShortcut("Ctrl+Shift+T")
        self.toc_action.setChecked(self.settings.value("toc", True, type=bool))
        self.toc_action.toggled.connect(self._on_toc_toggled)

        # 그림 슬라이드: 본문의 그림만 모아 한 장씩 크게 본다
        self.slides_action = QAction("그림", self)
        self.slides_action.setToolTip("문서의 그림만 슬라이드로 봅니다 — ← → 넘기기, Esc 닫기 (Ctrl+Shift+G)\n뷰어에서 그림을 눌러도 그 그림부터 열립니다")
        self.slides_action.setShortcut("Ctrl+Shift+G")
        self.slides_action.triggered.connect(self.show_slides)
        self.addAction(self.slides_action)  # 전체 화면에서 서식 줄이 숨어도 단축키가 듣게

        # 전체 화면: 뷰어만 화면 가득(F11 또는 Esc로 돌아옴)
        self.fullscreen_action = QAction("전체 화면 보기", self, checkable=True)
        self.fullscreen_action.setToolTip("뷰어만 화면 가득 봅니다 — 돌아오려면 F11 또는 Esc (F11)")
        self.fullscreen_action.setShortcut("F11")
        self.fullscreen_action.toggled.connect(self._on_fullscreen_toggled)
        self.addAction(self.fullscreen_action)  # 메뉴 줄을 숨겨도 F11이 듣게

        # A4 쪽 선: 뷰어 폭을 인쇄 폭에 맞추고 쪽이 끝나는 곳에 점선(인쇄는 A4·여백 15mm)
        self.a4_action = QAction("A4 쪽 선", self, checkable=True)
        self.a4_action.setToolTip(
            "뷰어를 A4 인쇄 폭(여백 15mm)으로 맞추고 쪽이 끝나는 곳에 빨간 점선을 그립니다\n"
            "그림·표 줄은 쪽 사이에서 잘리지 않고 다음 쪽으로 넘어가므로 실제 쪽 나눔은 선보다 조금 앞설 수 있습니다\n"
            "빨간 선을 위로 끌어 문단 앞에 놓으면 그 문단부터 다음 쪽에서 시작합니다(쪽 나눔, 파란 선은 두 번 눌러 지움)"
        )
        self.a4_action.setChecked(self.settings.value("a4Guide", False, type=bool))
        self.a4_action.toggled.connect(self._on_a4_toggled)

        # 소스: 끄면 원본 편집기를 숨기고 뷰어만 본다
        self.source_action = QAction("소스", self, checkable=True)
        self.source_action.setToolTip("원본(소스) 창을 보이거나 숨깁니다 — 끄면 뷰어만 보입니다 (Ctrl+Shift+E)")
        self.source_action.setShortcut("Ctrl+Shift+E")
        self.source_action.setChecked(self.settings.value("showSource", True, type=bool))
        self.source_action.toggled.connect(self._on_source_toggled)

        self.files = FileList()
        self.editor = Editor()
        self.preview = QWebEngineView()
        self.preview_page = PreviewPage(self.preview)
        self.preview.setPage(self.preview_page)
        # PDF는 Chromium 내장 PDF 보기로 띄운다(뷰어 자리를 PDF일 때만 이 뷰로 바꿔 끼움)
        self.pdf_view = QWebEngineView()
        for attr in (QWebEngineSettings.WebAttribute.PluginsEnabled, QWebEngineSettings.WebAttribute.PdfViewerEnabled):
            self.pdf_view.settings().setAttribute(attr, True)
        self.viewer_stack = QStackedWidget()
        self.viewer_stack.addWidget(self.preview)
        self.viewer_stack.addWidget(self.pdf_view)
        self._pdf_shown: Path | None = None  # pdf_view에 올라 있는 파일
        self._shown_doc: Doc | None = None  # 뷰어에 지금 그려진 문서(다른 문서로 옮겨 왔는지 알려고)
        self._office_jobs: dict[Path, OfficePdfWorker] = {}  # 원본 모양 PDF를 만드는 중인 파일
        self._office_warned = False  # Office가 없을 때 알림은 한 번만
        self._change_list: QDialog | None = None  # [바뀐 곳 목록] 작은 창
        self._viewer_editing = False  # 뷰어에서 고친 것을 원본에 넣는 중 → 뷰어를 다시 그리지 않는다(커서 유지)

        # 다른 프로그램이 파일을 바꾸면 알아채서 다시 읽는다
        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(self._on_file_changed)
        self._changed: set[Path] = set()
        self.reload_timer = QTimer(self, singleShot=True, interval=300)  # 저장이 끝날 때까지 잠깐 기다린다
        self.reload_timer.timeout.connect(self._reload_changed)
        self._asking_reload = False
        self._reloading = False  # 새로 불러와 본문을 바꾸는 중(내가 고친 것으로 치지 않음)

        # 자동 백업: 저장 안 된 문서를 30초마다 적어 둔다(갑자기 꺼져도 다음 실행 때 복구)
        self._backup_dir = autosave.backup_dir(
            Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
        )
        self._backup_sig: int | None = None
        self.autosave_timer = QTimer(self, interval=30_000)
        self.autosave_timer.timeout.connect(self._write_backup)
        self.autosave_timer.start()

        self._render_seq = 0  # 뷰어 그리기 요청 번호(화면 밖 스레드가 끝났을 때 더 새 요청이 있으면 버린다)
        self._render_jobs: list[RenderWorker] = []

        self.roots: list[Path] = []  # 폴더 올리기로 올린 폴더(트리 뿌리)
        self._items: dict[int, QTreeWidgetItem] = {}  # id(문서) → 목록 칸
        self._collapsed: set[str] = set()  # 접어 둔 폴더
        self._tree_sig: tuple | None = None  # 지금 그려진 트리 모양
        self.sort_mode = str(self.settings.value("sortMode", "added"))
        self.sort_reverse = self.settings.value("sortReverse", False, type=bool)

        self._tool_buttons: list[QToolButton] = []  # addWidget으로 넣은 단추(도구 줄 글자 보이기가 함께 바뀌게)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(6)
        self.splitter.setStyleSheet("QSplitter::handle { background: #d0d7de; } QSplitter::handle:hover { background: #8c959f; }")
        right = QWidget()  # 오른쪽: 서식 버튼 줄 + 뷰어
        right_box = QVBoxLayout(right)
        right_box.setContentsMargins(0, 0, 0, 0)
        right_box.setSpacing(0)
        self.format_bar = self._build_format_bar()
        right_box.addWidget(self.format_bar)
        right_box.addWidget(self.viewer_stack)
        for w in (self.files, self.editor, right):
            self.splitter.addWidget(w)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setSizes([200, 600, 600])
        self.setCentralWidget(self.splitter)

        self.render_timer = QTimer(self, singleShot=True, interval=150)
        self.render_timer.timeout.connect(self.render_preview)

        self.files.currentItemChanged.connect(self._on_item_changed)
        self.files.itemExpanded.connect(lambda it: self._on_folder_toggled(it, True))
        self.files.itemCollapsed.connect(lambda it: self._on_folder_toggled(it, False))
        self.files.filesDropped.connect(self.open_paths)
        self.files.pasted.connect(self.paste_paths)
        self.files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.files.customContextMenuRequested.connect(self._files_menu)
        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.verticalScrollBar().valueChanged.connect(self.sync_scroll)
        self._wire_preview_page()
        self.preview.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.preview.customContextMenuRequested.connect(self._preview_menu)
        self.preview.loadFinished.connect(self._on_preview_loaded)

        self._build_menu()
        self._build_find_bar()
        self._build_status()
        self._load_preview_shell()
        self._restore()
        self.editor.setVisible(self.source_action.isChecked())  # 소스 켬/끔 상태 복원
        self.new_file()
        self._restore_session()  # 지난번에 열어 둔 파일 목록(경로만 기억) 다시 열기

    # ---------- 메뉴 ----------
    def _build_menu(self) -> None:
        def act(menu, text, slot, shortcut=None) -> QAction:
            a = QAction(text, self)
            if shortcut:
                a.setShortcut(shortcut)
            a.triggered.connect(slot)
            menu.addAction(a)
            return a

        f = self.menuBar().addMenu("파일(&F)")
        a_new = act(f, "새 파일", self.new_file, QKeySequence.StandardKey.New)
        a_open = act(f, "파일 올리기(여러 개)...", self.open_files_dialog, QKeySequence.StandardKey.Open)
        act(f, "폴더 올리기...", self.open_folder_dialog, "Ctrl+Shift+O")
        a_path = act(f, "경로로 열기...", self.open_path_dialog, "Ctrl+L")
        a_path.setToolTip("파일·폴더 경로(복사한 링크)를 붙여 넣어 엽니다 — 폴더면 안의 파일을 모두 올립니다 (Ctrl+L)")
        self.reload_action = act(f, "새로 불러오기", self.reload_current, "F5")
        self.reload_action.setToolTip("다른 프로그램에서 바뀐 파일(목록에 ↻)을 파일에서 다시 읽습니다 (F5)")
        self.reload_action.setEnabled(False)
        self.reviewed_action = act(f, "비교 검토 완료", self.mark_reviewed, "Ctrl+F5")
        self.reviewed_action.setToolTip("새로 불러와 바뀐 부분(파란색)을 다 봤으면 눌러 보통 색으로 돌립니다 (Ctrl+F5)")
        self.reviewed_action.setEnabled(False)
        self.changes_action = act(f, "바뀐 곳 목록...", self.show_change_list, "Ctrl+Shift+F5")
        self.changes_action.setToolTip("새로 불러와 바뀐 줄(파란색)을 목록으로 봅니다 — 누르면 그 줄로 갑니다 (Ctrl+Shift+F5)")
        self.changes_action.setEnabled(False)
        f.addSeparator()
        a_save = act(f, "저장", self.save_current, QKeySequence.StandardKey.Save)
        act(f, "다른 이름으로 저장...", self.save_current_as, "Ctrl+Shift+S")
        act(f, "모두 저장", self.save_all, "Ctrl+Alt+S")
        f.addSeparator()
        act(f, "목록에서 닫기(체크한 파일 모두)", self.close_current, "Ctrl+W")
        self.close_checked_action = QAction("선택닫기", self)
        self.close_checked_action.setToolTip("목록에서 체크한 파일을 모두 닫습니다(저장 안 된 파일은 물어봄)")
        self.close_checked_action.triggered.connect(self.close_checked)
        self.delete_action = act(f, "파일 삭제(휴지통으로)...", lambda: self.delete_files())
        self.delete_action.setToolTip("체크한 파일(없으면 지금 보는 파일)을 디스크에서 지웁니다 — 휴지통으로 가므로 되살릴 수 있음")
        f.addSeparator()
        a_print = act(f, "체크한 파일 인쇄...", self.print_checked, QKeySequence.StandardKey.Print)
        a_pdf = act(f, "체크한 파일 PDF로 저장...", self.save_pdf, "Ctrl+Shift+P")
        act(f, "쪽을 그림으로 저장...", self.save_images)
        self.pdf2md_action = act(f, "PDF·HWP·Office를 마크다운으로 바꾸기", self.convert_pdfs, "Ctrl+Shift+M")
        self.pdf2md_action.setToolTip(
            "체크한 PDF·HWP·워드·PPT·엑셀(없으면 지금 보는 파일)을 같은 폴더에 '이름.md'로 바꿔 목록에 올립니다 — 그림은 옆 '이름_images' 폴더로"
        )
        f.addSeparator()
        act(f, "바탕화면에 바로가기 만들기", lambda: self.make_shortcut())
        act(f, ".md 파일을 mdEditor로 열기 등록...", self.register_file_assoc)
        act(f, ".md 파일 연결 등록 해제", self.unregister_file_assoc)
        a_fm = act(f, "폴더 오른쪽 클릭에 'mdEditor로 열기' 추가...", self.register_folder_menu)
        a_fm.setToolTip("탐색기에서 폴더를 오른쪽 클릭하면 'mdEditor로 열기'가 나오게 등록합니다(지금 사용자만)")
        act(f, "폴더 오른쪽 클릭 메뉴에서 빼기", self.unregister_folder_menu)
        f.addSeparator()
        act(f, "끝내기", self.close, "Ctrl+Q")

        e = self.menuBar().addMenu("편집(&E)")
        self.undo_action = act(e, "되돌리기\tCtrl+Z", lambda: self.history_clicked("undo"))
        self.undo_action.setToolTip("방금 고친 것을 되돌립니다 (Ctrl+Z) — 원본·뷰어에서 고친 것 모두")
        self.redo_action = act(e, "다시 하기\tCtrl+Y", lambda: self.history_clicked("redo"))
        self.redo_action.setToolTip("되돌린 것을 다시 합니다 (Ctrl+Y)")
        self.undo_action.setEnabled(False)
        self.redo_action.setEnabled(False)
        e.addSeparator()
        act(e, "찾기...", lambda: self.show_find(False), QKeySequence.StandardKey.Find)
        act(e, "바꾸기...", lambda: self.show_find(True), "Ctrl+H")
        act(e, "다음 찾기", lambda: self.find_next(False), "F3")
        act(e, "이전 찾기", lambda: self.find_next(True), "Shift+F3")
        e.addSeparator()
        e.addAction(self.image_action)
        e.addAction(self.symbol_action)
        e.addMenu(self.blank_menu)
        e.addSeparator()
        act(e, "AI로 다듬기...", self.ai_polish, "Ctrl+Shift+D")
        act(e, "AI API 키 넣기...", self.ai_set_key)

        v = self.menuBar().addMenu("보기(&V)")
        v.addAction(self.viewer_edit_action)
        v.addAction(self.source_action)
        v.addAction(self.toc_action)
        v.addAction(self.sync_action)
        v.addAction(self.a4_action)
        v.addSeparator()
        v.addAction(self.slides_action)
        v.addAction(self.fullscreen_action)
        v.addSeparator()
        self.auto_reload_action = QAction("바뀐 파일 자동으로 다시 읽기", self, checkable=True)
        self.auto_reload_action.setToolTip("켜면 다른 프로그램이 바꾼 파일을 F5 없이 바로 다시 읽습니다")
        self.auto_reload_action.setChecked(self.settings.value("autoReload", False, type=bool))
        self.auto_reload_action.toggled.connect(self._on_auto_reload_toggled)
        v.addAction(self.auto_reload_action)
        self.office_original_action = QAction("워드·PPT·엑셀을 원본 모양으로 보기(MS Office 필요)", self, checkable=True)
        self.office_original_action.setToolTip(
            "켜면 PC에 깔린 MS Office로 PDF를 만들어 원본과 같은 모양으로 봅니다(파일마다 처음 몇 초).\n"
            "끄면 글·표·그림만 뽑아 가볍게 봅니다(Office 없어도 됨)."
        )
        self.office_original_action.setChecked(self.settings.value("officeOriginal", False, type=bool))
        self.office_original_action.toggled.connect(self._on_office_original_toggled)
        v.addAction(self.office_original_action)
        # 지난 파일 목록 기억: 끌 때 열려 있던 파일을 다음 실행 때 그대로 다시 연다(경로만 기억 — 메모리 추가 사용 없음)
        self.restore_session_action = QAction("지난 파일 목록 기억하기", self, checkable=True)
        self.restore_session_action.setToolTip("켜면 끌 때 열려 있던 파일 목록을 다음 실행 때 그대로 다시 엽니다")
        self.restore_session_action.setChecked(self.settings.value("restoreSession", True, type=bool))
        self.restore_session_action.toggled.connect(lambda on: self.settings.setValue("restoreSession", on))
        v.addAction(self.restore_session_action)
        # 도구 단추 글자: 켜면 아이콘 아래 글자, 끄면 아이콘만(겨누면 풍선 도움말)
        self.toolbar_text_action = QAction("도구 단추에 글자 보이기", self, checkable=True)
        self.toolbar_text_action.setToolTip("끄면 도구 줄 단추가 아이콘만으로 보입니다(단추에 마우스를 겨누면 설명이 뜸)")
        self.toolbar_text_action.setChecked(self.settings.value("toolbarText", True, type=bool))
        self.toolbar_text_action.toggled.connect(self._on_toolbar_text_toggled)
        v.addAction(self.toolbar_text_action)
        v.addSeparator()
        act(v, "폴더 모두 펼치기", lambda: self.expand_folders(True))  # 목록에서 누른 폴더(없으면 모든 폴더)
        act(v, "폴더 모두 접기", lambda: self.expand_folders(False))

        # 모두선택: 누를 때마다 목록 전체 체크 ↔ 전체 해제(토글). 버튼은 '모두 체크됨'일 때 눌린 모양
        self.select_all_action = QAction("모두선택", self, checkable=True)
        self.select_all_action.setShortcut("Ctrl+Shift+A")
        self.select_all_action.setToolTip("목록의 파일을 모두 체크하거나, 모두 체크돼 있으면 모두 해제합니다 (Ctrl+Shift+A)")
        self.select_all_action.triggered.connect(self._toggle_check_all)
        self.files.itemChanged.connect(lambda _item: self._sync_select_all())

        s = self.menuBar().addMenu("선택(&S)")
        s.addAction(self.select_all_action)
        act(s, "모두 체크 해제", lambda: self._check_all(False))

        # 정렬: 목록 순서 기준(고르면 바로 다시 늘어놓고, 새로 올린 파일도 그 기준을 따른다)
        self.sort_menu = QMenu("목록 정렬", self)
        group = QActionGroup(self)
        for mode, label in SORT_MODES:
            a = QAction(label, self, checkable=True)
            a.setChecked(mode == self.sort_mode)
            a.triggered.connect(lambda _c=False, m=mode: self.set_sort(m, self.sort_reverse))
            group.addAction(a)
            self.sort_menu.addAction(a)
        self.sort_menu.addSeparator()
        self.sort_reverse_action = QAction("거꾸로", self, checkable=True)
        self.sort_reverse_action.setChecked(self.sort_reverse)
        self.sort_reverse_action.toggled.connect(lambda on: self.set_sort(self.sort_mode, on))
        self.sort_menu.addAction(self.sort_reverse_action)
        v.addSeparator()
        v.addMenu(self.sort_menu)
        sort_btn = QToolButton()
        sort_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        sort_btn.setMenu(self.sort_menu)
        sort_btn.setIcon(icons.get("sort"))
        sort_btn.setToolTip("파일 목록 정렬 기준")
        self._tool_buttons.append(sort_btn)

        h = self.menuBar().addMenu("도움말(&H)")
        act(h, "새 기능·변경 이력...", lambda: self.show_changelog())
        act(h, "업데이트 확인...", self.check_update)
        act(h, "기능 추가 요청...", self.request_feature)
        act(h, "mdEditor 정보...", self.show_about)

        bar = self.addToolBar("도구")
        bar.setObjectName("toolbar")
        bar.setMovable(False)
        for a, label, ic in (
            (a_new, "새 파일", "new"),
            (a_open, "파일 올리기", "open"),
            (self.reload_action, "새로 불러오기", "reload"),
            (self.reviewed_action, "검토완료", "reviewed"),
            (self.changes_action, "바뀐 곳", "changes"),
            (self.select_all_action, "모두선택", "select_all"),
            (self.close_checked_action, "선택닫기", "close"),
            ("sort", None, None),
            (a_save, "저장", "save"),
            (self.undo_action, "되돌리기", "undo"),
            (self.redo_action, "다시 하기", "redo"),
            (None, None, None),
            (a_print, "인쇄", "print"),
            (a_pdf, "PDF로 저장", "pdf"),
            (self.pdf2md_action, "MD로 바꾸기", "pdf2md"),
        ):
            if a is None:
                bar.addSeparator()
            elif a == "sort":
                bar.addWidget(sort_btn)
            else:
                a.setIcon(icons.get(ic))
                a.setIconText(label)  # 도구 줄에서는 짧은 이름(메뉴에는 원래 이름 그대로)
                bar.addAction(a)
                sc = a.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                if sc and sc not in a.toolTip():  # 단축키를 풍선 도움말에 보인다(예: 저장 (Ctrl+S))
                    a.setToolTip(f"{label} ({sc})")
        self.sort_button = sort_btn
        self._update_sort_button()
        self._apply_toolbar_style(self.toolbar_text_action.isChecked())

    def _apply_toolbar_style(self, text_on: bool) -> None:
        """도구 줄·서식 줄 단추 모양: 아이콘 아래 글자 ↔ 아이콘만."""
        style = Qt.ToolButtonStyle.ToolButtonTextUnderIcon if text_on else Qt.ToolButtonStyle.ToolButtonIconOnly
        for bar in (*self.findChildren(QToolBar, "toolbar"), self.format_bar):
            bar.setToolButtonStyle(style)
        for btn in self._tool_buttons:  # addWidget으로 넣은 단추는 줄 설정을 따라오지 않아 따로 바꾼다
            btn.setToolButtonStyle(style)

    def _on_toolbar_text_toggled(self, on: bool) -> None:
        self.settings.setValue("toolbarText", on)
        self._apply_toolbar_style(on)
        self.statusBar().showMessage(
            "도구 단추에 글자를 보입니다." if on else "도구 단추를 아이콘만으로 보입니다 — 마우스를 겨누면 설명이 뜹니다.", 4000
        )

    # ---------- 서식 버튼(오른쪽 위) — 왼쪽 원본에서 선택한 글자에 적용 ----------
    def _build_format_bar(self) -> QToolBar:
        bar = QToolBar("서식")
        bar.setStyleSheet("QToolBar { border-bottom: 1px solid #d0d7de; spacing: 2px; }")
        # 보기 메뉴에도 들어가는 공용 동작들의 아이콘(도구 줄·메뉴 양쪽에 보임)
        for action, name in (
            (self.source_action, "source"),
            (self.toc_action, "toc"),
            (self.sync_action, "sync"),
            (self.a4_action, "a4"),
            (self.slides_action, "image"),
            (self.fullscreen_action, "fullscreen"),
        ):
            action.setIcon(icons.get(name))

        size_btn = QToolButton()
        size_btn.setText("글자 크기")
        size_btn.setIcon(icons.get("size"))
        self._tool_buttons.append(size_btn)
        size_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(size_btn)
        for level in (1, 2, 3):
            menu.addAction(f"제목 {level}  ({'#' * level})", lambda lv=level: self.apply_format(lambda t, s, e: set_heading(t, s, e, lv)))
        menu.addAction("본문(제목 해제)", lambda: self.apply_format(lambda t, s, e: set_heading(t, s, e, 0)))
        menu.addSeparator()
        for label, px in (("아주 크게 (32px)", 32), ("크게 (24px)", 24), ("조금 크게 (18px)", 18), ("작게 (12px)", 12)):
            menu.addAction(label, lambda p=px: self.apply_format(lambda t, s, e: set_size(t, s, e, p)))
        menu.addAction("기본 크기(크기 지정 해제)", lambda: self.apply_format(lambda t, s, e: set_size(t, s, e, None)))
        size_btn.setMenu(menu)
        size_btn.setToolTip("제목 단계(#) 또는 글자 크기 지정(HTML)")
        bar.addWidget(size_btn)
        bar.addSeparator()

        def fmt_action(text: str, tip: str, left: str, right: str | None, shortcut: str | None, icon: str, bold=False, italic=False, under=False, strike=False):
            a = QAction(text, self)
            a.setIcon(icons.get(icon))
            f = a.font()
            f.setBold(bold)
            f.setItalic(italic)
            f.setUnderline(under)
            f.setStrikeOut(strike)
            a.setFont(f)
            a.setToolTip(f"{tip}{f' ({shortcut})' if shortcut else ''} — 원본: {left}글자{right or left}")
            if shortcut:
                a.setShortcut(shortcut)
            a.triggered.connect(lambda: self.apply_format(lambda t, s, e: toggle_wrap(t, s, e, left, right)))
            bar.addAction(a)

        fmt_action("굵게", "굵게", "**", None, "Ctrl+B", "bold", bold=True)
        fmt_action("기울임", "기울임", "*", None, "Ctrl+I", "italic", italic=True)
        fmt_action("밑줄", "밑줄", "<u>", "</u>", "Ctrl+U", "underline", under=True)
        fmt_action("취소선", "취소선", "~~", None, None, "strike", strike=True)

        # 글자색: <span style="color:…">. 같은 색을 다시 고르면 바꾸기, '색 지우기'로 해제
        color_btn = QToolButton()
        color_btn.setText("글자색")
        color_btn.setIcon(icons.get("color"))
        self._tool_buttons.append(color_btn)
        color_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        cmenu = QMenu(color_btn)
        for label, hexc in (("빨강", "#cf222e"), ("파랑", "#0969da"), ("초록", "#1a7f37"), ("주황", "#bc4c00"), ("보라", "#8250df"), ("회색", "#6e7781")):
            pix = icons.swatch(hexc)
            cmenu.addAction(pix, label, lambda c=hexc: self.apply_format(lambda t, s, e: set_color(t, s, e, c)))
        cmenu.addAction("다른 색...", self._pick_color)
        cmenu.addSeparator()
        cmenu.addAction("색 지우기(기본 검정)", lambda: self.apply_format(lambda t, s, e: set_color(t, s, e, None)))
        color_btn.setMenu(cmenu)
        color_btn.setToolTip("선택한 글자의 색을 바꿉니다 — 원본: <span style=\"color:#…\">글자</span>")
        bar.addWidget(color_btn)

        # 정렬: 선택한 줄(없으면 커서 줄)을 <div align="…">로 감싼다
        align_btn = QToolButton()
        align_btn.setText("정렬")
        align_btn.setIcon(icons.get("align_center"))
        self._tool_buttons.append(align_btn)
        align_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        amenu = QMenu(align_btn)
        for label, al, ic in (("왼쪽 정렬(기본)", "left", "align_left"), ("가운데 정렬", "center", "align_center"), ("오른쪽 정렬", "right", "align_right")):
            amenu.addAction(icons.get(ic), label, lambda a=al: self.apply_format(lambda t, s, e: set_align(t, s, e, a)))
        align_btn.setMenu(amenu)
        align_btn.setToolTip("선택한 줄(없으면 커서가 있는 줄)을 왼쪽·가운데·오른쪽으로 정렬합니다 — 원본: <div align=\"center\">")
        bar.addWidget(align_btn)
        bar.addSeparator()

        self.image_action = QAction("그림 넣기", self)
        self.image_action.setIcon(icons.get("insert_image"))
        self.image_action.setShortcut("Ctrl+Shift+I")
        self.image_action.setToolTip("그림 파일을 골라 커서 자리에 넣습니다 (Ctrl+Shift+I) — 문서 폴더 기준 상대 경로로 들어갑니다")
        self.image_action.triggered.connect(self.insert_images)
        bar.addAction(self.image_action)
        bar.addSeparator()

        # 빈칸: 마크다운은 빈칸을 하나로 줄이므로 &emsp;로 넣는다. 선택한 글자가 있으면 그 자리를 빈칸으로(문제 만들기)
        self.blank_menu = QMenu("빈칸 넣기", self)
        for label, width, under in (
            ("밑줄 빈칸 — 짧게", 3, True),
            ("밑줄 빈칸 — 보통", 6, True),
            ("밑줄 빈칸 — 길게", 12, True),
            ("빈칸(밑줄 없음) — 1칸", 1, False),
            ("빈칸(밑줄 없음) — 4칸", 4, False),
        ):
            self.blank_menu.addAction(label, lambda w=width, u=under: self.insert(blank(w, u)))
        self.blank_menu.addAction("괄호 빈칸 (    )", lambda: self.insert("(" + blank(4, False) + ")"))
        blank_btn = QToolButton()
        blank_btn.setText("빈칸")
        blank_btn.setIcon(icons.get("blank"))
        self._tool_buttons.append(blank_btn)
        blank_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        blank_btn.setMenu(self.blank_menu)
        blank_btn.clicked.connect(lambda: self.insert(blank(6)))
        blank_btn.setToolTip(
            "커서 자리에 밑줄 빈칸(______)을 넣습니다 — ▾에서 길이·밑줄 없는 빈칸·괄호 빈칸\n"
            "글자를 선택하고 누르면 그 글자 자리가 빈칸이 됩니다(빈칸 채우기 문제)"
        )
        bar.addWidget(blank_btn)

        self.symbol_action = QAction("특수기호", self)
        self.symbol_action.setIcon(icons.get("symbol"))
        self.symbol_action.setShortcut("Ctrl+F10")
        self.symbol_action.setToolTip("특수기호(※ ① → ± ℃ …)를 골라 커서 자리에 넣습니다 (Ctrl+F10)")
        self.symbol_action.triggered.connect(self.show_symbols)
        bar.addAction(self.symbol_action)
        bar.addSeparator()
        self.viewer_edit_action = QAction("뷰어 편집", self, checkable=True)
        self.viewer_edit_action.setIcon(icons.get("edit"))
        self.viewer_edit_action.setShortcut("Ctrl+E")
        self.viewer_edit_action.setToolTip(
            "켜면 오른쪽 뷰어에서 바로 글을 고칠 수 있습니다 — 고친 내용은 왼쪽 원본(마크다운)에 자동으로 들어갑니다 (Ctrl+E)\n"
            "고친 문단·제목·목록·표만 원본에서 바뀌고 나머지는 그대로입니다. 흐름도(Mermaid)는 원본에서 고치세요."
        )
        self.viewer_edit_action.setChecked(self.settings.value("viewerEdit", False, type=bool))
        self.viewer_edit_action.toggled.connect(self._on_viewer_edit_toggled)
        bar.addAction(self.viewer_edit_action)
        bar.addAction(self.source_action)
        bar.addAction(self.toc_action)
        bar.addAction(self.sync_action)
        bar.addAction(self.a4_action)
        bar.addSeparator()
        bar.addAction(self.slides_action)
        bar.addAction(self.fullscreen_action)
        self.fullscreen_action.setIconText("전체 화면")
        return bar

    def _on_focus_changed(self, _old, new) -> None:
        if new is self.editor:
            self._last_pane = "editor"
        elif new is not None and (new is self.preview or self.preview.isAncestorOf(new)):
            self._last_pane = "preview"

    def insert(self, new: str) -> None:
        """커서 자리에 글자를 넣는다(선택한 글자가 있으면 그것을 바꾼다)."""
        self.apply_format(lambda t, s, e: insert_text(t, s, e, new))

    def show_symbols(self) -> None:
        if self._symbols is None:
            self._symbols = SymbolDialog(self.insert, self)
        self._symbols.show()
        self._symbols.raise_()
        self._symbols.activateWindow()

    # ---------- 찾기·바꾸기(아래쪽 줄) ----------
    def _build_find_bar(self) -> None:
        bar = QToolBar("찾기", self)
        bar.setObjectName("findbar")
        bar.setMovable(False)
        self.find_edit = QLineEdit(placeholderText="찾을 글자")
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.setMaximumWidth(260)
        self.find_edit.textEdited.connect(lambda _t: self.find_next(False, from_start=True))
        self.find_edit.returnPressed.connect(lambda: self.find_next(False))
        self.replace_edit = QLineEdit(placeholderText="바꿀 글자")
        self.replace_edit.setClearButtonEnabled(True)
        self.replace_edit.setMaximumWidth(260)
        self.replace_edit.returnPressed.connect(self.replace_one)
        self.find_case = QCheckBox("대소문자")
        self.find_word = QCheckBox("낱말 단위")
        for box in (self.find_case, self.find_word):
            box.toggled.connect(lambda _on: self.find_next(False, from_start=True))
        self.find_count = QLabel()
        self.find_count.setMinimumWidth(90)

        bar.addWidget(QLabel(" 찾기 "))
        bar.addWidget(self.find_edit)
        bar.addAction("◀ 이전", lambda: self.find_next(True)).setToolTip("이전 찾기 (Shift+F3)")
        bar.addAction("다음 ▶", lambda: self.find_next(False)).setToolTip("다음 찾기 (Enter, F3)")
        bar.addWidget(self.find_case)
        bar.addWidget(self.find_word)
        bar.addWidget(self.find_count)
        bar.addSeparator()
        one = bar.addAction("바꾸기", self.replace_one)
        one.setToolTip("찾은 곳 하나를 바꾸고 다음으로 (Enter)")
        every = bar.addAction("모두 바꾸기", self.replace_all)
        every.setToolTip("문서 안의 모든 곳을 한 번에 바꿉니다 — Ctrl+Z 한 번으로 되돌림")
        self._replace_widgets = [bar.insertWidget(one, QLabel(" 바꾸기 ")), bar.insertWidget(one, self.replace_edit), one, every]
        bar.addSeparator()
        bar.addAction("닫기", self.hide_find).setToolTip("찾기 줄 닫기 (Esc)")
        esc = QAction(bar)
        esc.setShortcut("Esc")
        esc.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        esc.triggered.connect(self.hide_find)
        bar.addAction(esc)
        self.addToolBar(Qt.ToolBarArea.BottomToolBarArea, bar)
        bar.hide()
        self.find_bar = bar

    def _find_in_editor(self) -> bool:
        """원본 창에서 찾을지(아니면 뷰어에서). 원본을 숨겼거나 PDF·그림이면 뷰어에서 찾는다(바꾸기는 안 됨)."""
        return self.current is not None and not self.current.view_only and self.editor.isVisible()

    def _view(self) -> QWebEngineView:
        return self.pdf_view if self.current is not None and self.current.is_pdf else self.preview

    def show_find(self, replace: bool) -> None:
        """찾기(Ctrl+F)·바꾸기(Ctrl+H) 줄을 연다. 원본에서 한 줄 안의 글자를 골라 두었으면 그것을 찾는다."""
        self.find_bar.show()
        can_replace = self._find_in_editor()
        for a in self._replace_widgets:
            a.setVisible(can_replace)
        sel = self.editor.textCursor().selectedText() if can_replace else ""
        if sel and " " not in sel:
            self.find_edit.setText(sel)
        target = self.replace_edit if replace and can_replace and self.find_edit.text() else self.find_edit
        target.setFocus()
        target.selectAll()
        if self.find_edit.text():
            self.find_next(False, from_start=True)

    def hide_find(self) -> None:
        self.find_bar.hide()
        self._view().findText("")  # 뷰어의 찾기 표시 지우기
        if self._find_in_editor():
            self.editor.setFocus()

    def _spans(self, text: str) -> list[tuple[int, int]]:
        return find_all(text, self.find_edit.text(), self.find_case.isChecked(), self.find_word.isChecked())

    def _show_found(self, ok: bool, msg: str) -> None:
        self.find_count.setText(msg)
        self.find_edit.setStyleSheet("" if ok or not self.find_edit.text() else "QLineEdit { background: #ffebe9; }")

    def find_next(self, back: bool = False, from_start: bool = False) -> None:
        """다음(back이면 이전) 찾은 곳을 고른다. from_start: 지금 고른 곳부터 다시 찾는다(찾을 글자를 고칠 때)."""
        if not self.find_bar.isVisible():
            self.show_find(False)
            return
        query = self.find_edit.text()
        if not query:
            self._show_found(True, "")
            return
        if not self._find_in_editor():  # 뷰어(또는 PDF)에서 찾기
            flags = QWebEnginePage.FindFlag(0)
            if back:
                flags |= QWebEnginePage.FindFlag.FindBackward
            if self.find_case.isChecked():
                flags |= QWebEnginePage.FindFlag.FindCaseSensitively
            self._view().findText(
                query, flags, lambda r: self._show_found(r.numberOfMatches() > 0, f"{r.activeMatch()}/{r.numberOfMatches()}" if r.numberOfMatches() else "없음")
            )
            return
        text = self.current.qdoc.toPlainText()
        spans = self._spans(text)
        cur = self.editor.textCursor()
        s, e = q_to_py(text, cur.selectionStart()), q_to_py(text, cur.selectionEnd())
        i = next_match(spans, s if (back or from_start) else e, back)
        if i is None:
            self._show_found(False, "없음")
            return
        ms, me = spans[i]
        cur.setPosition(py_to_q(text, ms))
        cur.setPosition(py_to_q(text, me), QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cur)
        self.editor.centerCursor()
        self._show_found(True, f"{i + 1}/{len(spans)}")

    def replace_one(self) -> None:
        """고른 곳이 찾은 글자면 바꾸고, 다음 찾은 곳으로 간다."""
        if not self._find_in_editor() or not self.find_edit.text():
            return
        text = self.current.qdoc.toPlainText()
        cur = self.editor.textCursor()
        if (q_to_py(text, cur.selectionStart()), q_to_py(text, cur.selectionEnd())) in self._spans(text):
            cur.insertText(self.replace_edit.text())
            self.editor.setTextCursor(cur)
        self.find_next(False)

    def replace_all(self) -> None:
        if not self._find_in_editor() or not self.find_edit.text():
            return
        text = self.current.qdoc.toPlainText()
        spans = self._spans(text)
        if not spans:
            self._show_found(False, "없음")
            return
        repl = self.replace_edit.text()
        cur = QTextCursor(self.current.qdoc)
        cur.beginEditBlock()  # 되돌리기 한 번에 모두 취소
        for s, e in reversed(spans):  # 뒤에서부터 바꿔야 앞쪽 위치가 그대로다
            cur.setPosition(py_to_q(text, s))
            cur.setPosition(py_to_q(text, e), QTextCursor.MoveMode.KeepAnchor)
            cur.insertText(repl)
        cur.endEditBlock()
        self._show_found(True, f"{len(spans)}곳 바꿈")
        self.statusBar().showMessage(f"'{self.find_edit.text()}' → '{repl}': {len(spans)}곳을 바꿨습니다 (Ctrl+Z로 되돌리기)", 5000)

    def apply_format(self, fn) -> None:
        """선택한 글자(없으면 커서 위치)에 서식을 적용. 같은 버튼을 다시 누르면 해제된다. 되돌리기 한 번에 취소.
        마지막으로 뷰어를 눌렀으면 뷰어에서 선택한 글자를 원본에서 찾아 적용한다."""
        if self.current is None or self.current.view_only:
            return
        if self._last_pane == "preview":
            self.preview_page.runJavaScript("selectionInfo()", 0, lambda info: self._apply_from_preview(fn, info))
        else:
            self._apply_in_editor(fn)

    def _apply_from_preview(self, fn, info: str) -> None:
        if not info:  # 뷰어에 선택이 없으면 원본 커서 위치에
            self._apply_in_editor(fn)
            return
        d = json.loads(info)
        text = self.current.qdoc.toPlainText()
        hit = locate_in_source(text, d["line"], d["end"], d["text"], d["before"])
        if hit is None:
            QMessageBox.information(
                self, "서식", "뷰어에서 고른 글자를 원본에서 찾지 못했습니다.\n왼쪽 원본에서 글자를 선택한 뒤 다시 눌러 주세요."
            )
            return
        cur = self.editor.textCursor()
        cur.setPosition(py_to_q(text, hit[0]))
        cur.setPosition(py_to_q(text, hit[1]), QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cur)
        self._apply_in_editor(fn, keep_view=True)

    def _apply_in_editor(self, fn, keep_view: bool = False) -> None:
        text = self.current.qdoc.toPlainText()
        cur = self.editor.textCursor()
        s, e = q_to_py(text, cur.selectionStart()), q_to_py(text, cur.selectionEnd())
        bar = self.editor.verticalScrollBar()
        top = bar.value()
        rs, re_, new, ns, ne = fn(text, s, e)
        cur.beginEditBlock()
        cur.setPosition(py_to_q(text, rs))
        cur.setPosition(py_to_q(text, re_), QTextCursor.MoveMode.KeepAnchor)
        cur.insertText(new)
        cur.endEditBlock()
        after = text[:rs] + new + text[re_:]
        cur.setPosition(py_to_q(after, ns))
        cur.setPosition(py_to_q(after, ne), QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cur)
        if keep_view:  # 뷰어에서 작업 중이면 화면이 튀지 않게 원래 위치 유지
            self._from_preview = True
            bar.setValue(top)
            self._from_preview = False
        else:
            self.editor.setFocus()

    # ---------- 파일 목록 ----------
    def _item_of(self, doc: Doc) -> QTreeWidgetItem | None:
        return self._items.get(id(doc))

    def _checked(self) -> list[Doc]:
        """체크한 파일(보이는 순서대로)."""
        return [
            it.data(0, Qt.ItemDataRole.UserRole) for it in self.files.leaves() if it.checkState(0) == Qt.CheckState.Checked
        ]

    def _refresh_item(self, doc: Doc) -> None:
        item = self._item_of(doc)
        if item:
            mark = ("● " if doc.dirty else "") + ("↻ " if doc.changed_outside or doc.reloaded else "")
            item.setText(0, mark + doc.name)
            tip = str(doc.path) if doc.path else "저장하지 않은 새 문서"
            if doc.changed_outside:
                tip += "\n다른 프로그램에서 바뀌었습니다 — 새로 불러오기(F5)"
            elif doc.reloaded:
                tip += "\n바뀐 내용을 새로 불러왔습니다(바뀐 부분은 파란색) — 다 봤으면 [검토완료](Ctrl+F5)"
            item.setToolTip(0, tip)
            color = "#bc4c00" if doc.changed_outside else "#0969da" if doc.reloaded else None  # 주황: 읽기 전, 파랑: 읽음·검토 전
            item.setForeground(0, QColor(color) if color else self.files.palette().text())
        if doc is self.current:
            self.setWindowTitle(f"{doc.name}{' *' if doc.dirty else ''} — mdEditor v{__version__}")
            self.reload_action.setEnabled(doc.changed_outside)

    def _add_doc(self, doc: Doc) -> None:
        doc.qdoc.setParent(self)  # 목록에서 닫아도 편집기가 잠시 쥐고 있을 수 있어 창이 소유
        doc.qdoc.setDocumentLayout(QPlainTextDocumentLayout(doc.qdoc))
        doc.qdoc.setDefaultFont(self.editor.font())
        doc.qdoc.contentsChanged.connect(lambda d=doc: self._refresh_item(d))
        doc.qdoc.contentsChanged.connect(lambda d=doc: self._on_doc_edited(d))
        doc.qdoc.undoAvailable.connect(lambda _on, d=doc: d is self.current and self._update_history_buttons())
        doc.qdoc.redoAvailable.connect(lambda _on, d=doc: d is self.current and self._update_history_buttons())
        self.docs.append(doc)
        self._watch(doc)
        self._apply_sort()
        self.files.setCurrentItem(self._item_of(doc))

    def _rebuild_list(self) -> None:
        """파일 목록 트리를 문서·올린 폴더·정렬 기준대로 새로 그린다(체크·펼침·지금 보는 파일·스크롤은 그대로)."""
        checked = {id(d) for d in self._checked()}
        collapsed = set(self._collapsed)
        bar = self.files.verticalScrollBar()
        top = bar.value()
        folder_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        self.files.blockSignals(True)
        try:
            self.files.clear()
            self._items = {}

            def add(parent: QTreeWidgetItem, nodes: list) -> None:
                for node in nodes:
                    item = QTreeWidgetItem(parent)
                    if node[0] == "dir":
                        path = node[1]
                        item.setText(0, path.name or str(path))
                        item.setToolTip(0, str(path))
                        item.setIcon(0, folder_icon)
                        item.setData(0, Qt.ItemDataRole.UserRole + 1, str(path))
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                        item.setCheckState(0, Qt.CheckState.Unchecked)
                        add(item, node[2])  # 안의 파일 체크에 따라 폴더 체크(일부만이면 '반쯤')가 정해진다
                        item.setExpanded(str(path) not in collapsed)
                    else:
                        doc = node[1]
                        item.setData(0, Qt.ItemDataRole.UserRole, doc)
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        item.setCheckState(0, Qt.CheckState.Checked if id(doc) in checked else Qt.CheckState.Unchecked)
                        self._items[id(doc)] = item
                        self._refresh_item(doc)

            add(self.files.invisibleRootItem(), tree_of(self.docs, self.roots, self.sort_mode, self.sort_reverse))
            if self.current is not None and (cur := self._item_of(self.current)):
                self.files.setCurrentItem(cur)
        finally:
            self.files.blockSignals(False)
        bar.setValue(top)
        self._sync_select_all()

    def _on_folder_toggled(self, item: QTreeWidgetItem, expanded: bool) -> None:
        if path := item.data(0, Qt.ItemDataRole.UserRole + 1):  # 접은 폴더는 다시 그려도 접힌 채로
            (self._collapsed.discard if expanded else self._collapsed.add)(path)

    @staticmethod
    def _is_folder(item: QTreeWidgetItem | None) -> bool:
        return item is not None and bool(item.data(0, Qt.ItemDataRole.UserRole + 1))

    def _set_expanded_tree(self, item: QTreeWidgetItem, on: bool) -> None:
        """폴더 칸과 그 안의 하위 폴더를 모두 펼치거나 접는다(접은 상태는 _collapsed에 기억됨)."""
        if self._is_folder(item):
            item.setExpanded(on)
        for i in range(item.childCount()):
            self._set_expanded_tree(item.child(i), on)

    def expand_folders(self, on: bool, item: QTreeWidgetItem | None = None) -> None:
        """고른 폴더(목록에서 누른 폴더)를 하위 폴더까지 모두 펼치기/접기. 폴더를 고르지 않았으면 모든 폴더."""
        if item is None:
            cur = self.files.currentItem()
            item = cur if self._is_folder(cur) else self.files.invisibleRootItem()
        self._set_expanded_tree(item, on)

    def _files_menu(self, pos: QPoint) -> None:
        """파일 목록 오른쪽 클릭: 폴더 펼치기·접기."""
        item = self.files.itemAt(pos)
        menu = QMenu(self)
        if self._is_folder(item):
            menu.addAction("이 폴더 모두 펼치기(하위 폴더까지)", lambda: self.expand_folders(True, item))
            menu.addAction("이 폴더 모두 접기(하위 폴더까지)", lambda: self.expand_folders(False, item))
            menu.addSeparator()
        root = self.files.invisibleRootItem()
        menu.addAction("모든 폴더 펼치기", lambda: self.expand_folders(True, root))
        menu.addAction("모든 폴더 접기", lambda: self.expand_folders(False, root))
        doc = item.data(0, Qt.ItemDataRole.UserRole) if item is not None and not self._is_folder(item) else None
        menu.addSeparator()
        menu.addAction("복사한 파일·경로 열기 (Ctrl+V)", self.paste_paths)
        if doc is not None and doc.path is not None:
            menu.addSeparator()
            menu.addAction("이 파일 삭제(휴지통으로)...", lambda: self.delete_files([doc]))
        menu.exec(self.files.viewport().mapToGlobal(pos))

    def _on_item_changed(self, item: QTreeWidgetItem | None, _prev) -> None:
        if item is None:
            return
        doc: Doc | None = item.data(0, Qt.ItemDataRole.UserRole)
        if doc is None:  # 폴더 칸: 보던 파일을 그대로 둔다
            return
        if self.current is not None and self.current is not doc:
            self.current.editor_y = self.editor.verticalScrollBar().value()  # 읽던 위치를 기억해 두고 옮긴다
        self.current = doc
        self.editor.setDocument(doc.qdoc)
        self.editor.setReadOnly(doc.view_only)
        self.editor.verticalScrollBar().setValue(doc.editor_y)  # 처음 여는 문서는 0 = 맨 위
        if doc.editor_y:  # 긴 문서는 줄 배치가 끝난 뒤에야 스크롤 범위가 잡혀 한 번 더 맞춘다
            QTimer.singleShot(0, lambda d=doc, y=doc.editor_y: d is self.current and self.editor.verticalScrollBar().setValue(y))
        if doc.is_pdf:
            placeholder = (
                "PDF 파일은 오른쪽 뷰어에서 보기만 합니다(원본 편집 없음).\n"
                "마크다운으로 고치려면 위쪽 [MD로 바꾸기](Ctrl+Shift+M)로 바꾸세요."
            )
        elif doc.is_image:
            placeholder = "그림 파일은 오른쪽 뷰어에서 보기만 합니다(원본 편집 없음).\n뷰어에서 그림을 누르면 크게 볼 수 있습니다."
        else:
            placeholder = ""
        self.editor.setPlaceholderText(placeholder)
        self.editor.setFocus()
        self._refresh_item(doc)
        self._show_changes()
        self.render_preview()
        self._update_status()
        self._update_history_buttons()

    # ---------- 상태 표시줄(맨 아래) ----------
    def _build_status(self) -> None:
        sb = self.statusBar()
        sb.setStyleSheet("QStatusBar { border-top: 1px solid #d0d7de; } QStatusBar QLabel { padding: 0 8px; }")
        self.st_path = QLabel()
        self.st_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)  # 경로를 끌어 복사 가능
        self.st_kind = QLabel()
        self.st_pos = QLabel()
        self.st_enc = QLabel()
        self.st_sync = QLabel()
        sb.addWidget(self.st_path, 1)  # 왼쪽: 파일 경로(남는 폭 전부)
        for w in (self.st_kind, self.st_pos, self.st_enc, self.st_sync):
            sb.addPermanentWidget(w)
        ver = QToolButton()  # 맨 오른쪽 버전 — 누르면 변경 이력
        ver.setText(f"v{__version__}")
        ver.setAutoRaise(True)
        ver.setToolTip("새 기능·변경 이력 보기")
        ver.clicked.connect(lambda: self.show_changelog())
        sb.addPermanentWidget(ver)
        self.editor.cursorPositionChanged.connect(self._update_pos)
        self.sync_action.toggled.connect(lambda _on: self._update_status())

    def _update_status(self) -> None:
        d = self.current
        if d is None:
            return
        self.st_path.setText(str(d.path) if d.path else "(저장하지 않은 새 문서)")
        self.st_path.setToolTip(str(d.path) if d.path else "")
        self.st_kind.setText(
            {
                "txt": "텍스트(.txt) → 저장 시 .md", "json": "JSON", "yaml": "YAML", "csv": "CSV", "tsv": "TSV",
                "pdf": "PDF(보기만)", "image": "그림(보기만)", "hwp": "HWP(보기만) — 고치려면 MD로 바꾸기",
                "office": "워드·PPT·엑셀(보기만) — 고치려면 MD로 바꾸기",
            }.get(d.kind, "마크다운")
        )
        self.st_enc.setText("" if d.view_only else f"{d.encoding} · {'CRLF' if d.newline == chr(13) + chr(10) else 'LF'}")
        self.st_sync.setText("동시보기 켬" if self.sync_action.isChecked() else "동시보기 끔")
        self._update_pos()

    def _update_pos(self) -> None:
        c = self.editor.textCursor()
        sel = abs(c.selectionEnd() - c.selectionStart())
        lines = self.editor.document().blockCount()
        text = f"줄 {c.blockNumber() + 1}/{lines}, 칸 {c.positionInBlock() + 1}"
        self.st_pos.setText(text + (f" · {sel}자 선택" if sel else ""))

    def _check_all(self, on: bool) -> None:
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        self.files.blockSignals(True)
        try:
            for item in self.files.leaves():  # 폴더 칸은 안의 파일을 따라 저절로 바뀐다
                item.setCheckState(0, state)
        finally:
            self.files.blockSignals(False)
        self._sync_select_all()

    def _all_checked(self) -> bool:
        leaves = self.files.leaves()
        return bool(leaves) and all(it.checkState(0) == Qt.CheckState.Checked for it in leaves)

    def _toggle_check_all(self) -> None:
        on = not self._all_checked()
        self._check_all(on)
        self.statusBar().showMessage(f"{len(self.docs)}개 파일을 모두 체크했습니다." if on else "체크를 모두 풀었습니다.", 3000)

    def _sync_select_all(self) -> None:
        """하나씩 체크를 바꿔도 버튼 모양이 실제 상태(모두 체크됨 여부)를 따라가게."""
        self.select_all_action.setChecked(self._all_checked())

    # ---------- 목록 정렬 ----------
    def set_sort(self, mode: str, reverse: bool) -> None:
        self.sort_mode, self.sort_reverse = mode, reverse
        self.settings.setValue("sortMode", mode)
        self.settings.setValue("sortReverse", reverse)
        self._update_sort_button()
        self._apply_sort()
        label = dict(SORT_MODES).get(mode, mode)
        self.statusBar().showMessage(f"목록을 '{label}'{' 거꾸로' if reverse else ''} 정렬했습니다.", 3000)

    def _update_sort_button(self) -> None:
        label = dict(SORT_MODES).get(self.sort_mode, "올린 순서")
        self.sort_button.setText(f"정렬: {label.split('(')[0]}{' ↑' if self.sort_reverse else ''}")

    def _apply_sort(self) -> None:
        """목록을 정렬 기준대로 다시 늘어놓는다. 모양(폴더·순서)이 그대로면 다시 그리지 않는다."""
        self.roots = [r for r in self.roots if any(d.path and d.path.is_relative_to(r) for d in self.docs)]
        tree = tree_of(self.docs, self.roots, self.sort_mode, self.sort_reverse)

        def sig(nodes: list) -> tuple:
            return tuple((n[0], str(n[1]), sig(n[2])) if n[0] == "dir" else ("doc", id(n[1])) for n in nodes)

        if (s := sig(tree)) != self._tree_sig:
            self._tree_sig = s
            self._rebuild_list()

    # ---------- 열기 ----------
    def new_file(self) -> None:
        self.untitled_count += 1
        self._add_doc(Doc(path=None, untitled_no=self.untitled_count))

    def open_files_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "마크다운 파일 올리기", self._last_dir(), MD_FILTER)
        self.open_paths(paths)

    def open_folder_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "폴더 올리기", self._last_dir())
        if folder:
            self.open_paths([folder])

    def open_path_dialog(self) -> None:
        """경로로 열기: 복사해 둔 경로가 있으면 미리 채운다. 한 줄에 하나, 파일·폴더 모두."""
        guess = "\n".join(p for p in paths_from_text(QGuiApplication.clipboard().text()) if Path(p).exists())
        text, ok = QInputDialog.getMultiLineText(
            self, "경로로 열기", "열 파일·폴더 경로 (한 줄에 하나 — 복사한 경로를 붙여 넣으세요):", guess
        )
        if ok:
            self.open_typed_paths(text)

    # ---------- AI로 다듬기(#12) ----------
    def ai_set_key(self) -> bool:
        """사용자의 Claude API 키를 받아 이 PC 설정에 둔다. 빈 칸으로 확인하면 지운다."""
        key, ok = QInputDialog.getText(
            self,
            "AI API 키 넣기",
            "Claude API 키 (sk-ant-…)\n"
            "platform.claude.com의 [API Keys]에서 만듭니다. 쓴 만큼 그 계정에 요금이 붙습니다.\n"
            "키는 이 PC의 사용자 설정에만 저장됩니다. 빈 칸으로 확인하면 지웁니다.",
            QLineEdit.EchoMode.Password,
            str(self.settings.value("aiApiKey", "")),
        )
        if not ok:
            return False
        key = key.strip()
        if key:
            self.settings.setValue("aiApiKey", key)
        else:
            self.settings.remove("aiApiKey")
        self.statusBar().showMessage("AI API 키를 저장했습니다." if key else "AI API 키를 지웠습니다.", 3000)
        return bool(key)

    def ai_polish(self) -> None:
        """원본에서 고른 부분(없으면 문서 전체)을 AI가 다듬어 그 자리에 넣는다. Ctrl+Z 한 번으로 되돌린다."""
        from mdeditor.ai import DEFAULT_ASK

        d = self.current
        if d is None or d.kind != "md" or d.view_only:
            QMessageBox.information(self, "AI로 다듬기", "마크다운 문서를 열고 해 주세요.")
            return
        if getattr(self, "_ai_worker", None) is not None:
            self.statusBar().showMessage("AI가 아직 다듬는 중입니다.", 3000)
            return
        if not self.settings.value("aiApiKey", "") and not self.ai_set_key():
            return
        cur = self.editor.textCursor()
        start, end = (cur.selectionStart(), cur.selectionEnd()) if cur.hasSelection() else (0, d.qdoc.characterCount() - 1)
        where = "고른 부분" if cur.hasSelection() else "문서 전체"
        ask, ok = QInputDialog.getMultiLineText(
            self, "AI로 다듬기", f"{where}를 어떻게 다듬을까요?", str(self.settings.value("aiAsk", DEFAULT_ASK))
        )
        if not ok or not ask.strip():
            return
        self.settings.setValue("aiAsk", ask)
        cur.setPosition(start)
        cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        text = cur.selection().toPlainText()
        if not text.strip():
            return
        self._ai_job = (d, start, end, text)
        self._ai_worker = AiWorker(str(self.settings.value("aiApiKey")), text, ask, self)
        self._ai_worker.done.connect(self._ai_done)
        self._ai_worker.start()
        self.statusBar().showMessage(f"AI가 {where}를 다듬는 중입니다… (글이 길면 1분 넘게 걸립니다)")

    def _ai_done(self, new: str | None, err: str | None) -> None:
        d, start, end, text = self._ai_job
        self._ai_worker = None
        self.statusBar().clearMessage()
        if err:
            QMessageBox.warning(self, "AI로 다듬기", err)
            return
        if d not in self.docs:
            return
        cur = QTextCursor(d.qdoc)
        cur.setPosition(start)
        cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        if cur.selection().toPlainText() != text:
            QMessageBox.warning(self, "AI로 다듬기", "기다리는 동안 글이 바뀌어 넣지 않았습니다. 다시 해 주세요.")
            return
        if text.endswith("\n") and not new.endswith("\n"):
            new += "\n"
        if new == text:
            self.statusBar().showMessage("AI가 고칠 곳을 찾지 못했습니다.", 4000)
            return
        cur.insertText(new)
        self.statusBar().showMessage("AI가 다듬은 글을 넣었습니다. 마음에 들지 않으면 Ctrl+Z로 되돌립니다.", 8000)

    def paste_paths(self) -> None:
        """파일 목록에서 Ctrl+V: 탐색기에서 복사한 파일·폴더, 또는 복사한 경로 글을 연다."""
        mime = QGuiApplication.clipboard().mimeData()
        files = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()] if mime.hasUrls() else []
        if files:
            self.open_paths(files)
        elif paths_from_text(mime.text()):
            self.open_typed_paths(mime.text())
        else:
            self.statusBar().showMessage("붙여 넣을 파일·경로가 없습니다 — 파일이나 경로를 먼저 복사하세요.", 5000)

    def open_typed_paths(self, text: str) -> None:
        paths = paths_from_text(text)
        found = [p for p in paths if Path(p).exists()]
        if found:
            self.open_paths(found)
        missing = [p for p in paths if p not in found]
        if missing:
            QMessageBox.warning(self, "경로로 열기", "다음 경로를 찾지 못했습니다.\n" + "\n".join(f"  • {p}" for p in missing))

    def open_paths(self, paths: list[str]) -> None:
        files: list[Path] = []
        folders: list[Path] = []
        for p in map(Path, paths):
            if p.is_dir():
                folders.append(p.resolve())
                files += sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in MD_SUFFIXES)
            elif p.is_file():
                files.append(p)
        if not files:
            return
        self.settings.setValue("lastDir", str(files[-1].parent))
        # 아무것도 쓰지 않은 첫 새 문서는 자리만 차지하므로 치운다
        if len(self.docs) == 1 and self.docs[0].path is None and not self.docs[0].qdoc.toPlainText():
            self._remove_doc(self.docs[0])
        for folder in folders:  # 올린 폴더는 하위 폴더까지 트리로 보인다
            self.roots = add_root(self.roots, folder)
        last = None
        for f in files:
            f = f.resolve()
            existing = next((d for d in self.docs if d.path == f), None)
            if existing:
                last = existing
                continue
            base = None
            try:
                kind = kind_of(f)
                if kind in ("pdf", "image"):  # 뷰어가 파일을 직접 보여 준다 — 본문을 읽지 않는다
                    text, enc, newline = "", "", "\n"
                elif kind in ("hwp", "office"):  # HWP·워드·PPT·엑셀은 마크다운으로 바꿔 보여 준다(보기 전용)
                    text, base = self._load_converted(f)
                    enc, newline = "", "\n"
                else:
                    text, enc, newline = read_text(f)
            except Exception as e:  # noqa: BLE001 — 읽기 실패·암호 HWP·깨진 파일: 그 파일만 건너뛴다
                QMessageBox.warning(self, "열기 실패", f"{f}\n{e}")
                continue
            doc = Doc(path=f, saved_text=text, encoding=enc, newline=newline, stamp=file_stamp(f), base_override=base)
            doc.qdoc.setPlainText(text)
            doc.qdoc.setModified(False)
            self._add_doc(doc)
            last = doc
        self._apply_sort()  # 올린 폴더가 기존 폴더를 품으면 트리 모양이 바뀐다
        if last and (item := self._item_of(last)):
            self.files.setCurrentItem(item)
        self.statusBar().showMessage(f"{len(files)}개 파일을 올렸습니다.", 4000)

    @staticmethod
    def _cache_dir(f: Path) -> Path:
        """HWP·Office를 보여 줄 때 꺼낸 그림·만든 PDF를 두는 임시 폴더(파일의 고친 시각마다 따로)."""
        stamp = file_stamp(f)
        if kind_of(f) == "hwp":  # 예전과 같은 폴더 이름
            return Path(tempfile.gettempdir()) / "mdEditor-hwp" / f"{pdf2md._safe(f.stem)}-{int((stamp or (0, 0))[0])}"
        ext = f.suffix.lower().lstrip(".")
        return Path(tempfile.gettempdir()) / "mdEditor-office" / f"{pdf2md._safe(f.stem)}-{ext}-{int((stamp or (0, 0))[0])}"

    def _load_converted(self, f: Path) -> tuple[str, Path]:
        """HWP·워드·PPT·엑셀을 마크다운으로 바꿔 읽는다. 그림은 임시 폴더에 꺼내 뷰어가 가리킨다(원본 옆에는 아무것도 안 만듦)."""
        cache = self._cache_dir(f)
        cache.mkdir(parents=True, exist_ok=True)
        convert = hwp2md.convert if kind_of(f) == "hwp" else office2md.convert
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)  # 그림 많은 파일은 1~2초
        try:
            return convert(f, cache / f"{f.stem}.md"), cache
        finally:
            QApplication.restoreOverrideCursor()

    # ---------- 바뀐 파일 다시 읽기(감지) ----------
    def _watch(self, doc: Doc) -> None:
        if doc.path and str(doc.path) not in self.watcher.files() and doc.path.exists():
            self.watcher.addPath(str(doc.path))

    def _unwatch(self, doc: Doc) -> None:
        if doc.path and str(doc.path) in self.watcher.files():
            if not any(d is not doc and d.path == doc.path for d in self.docs):
                self.watcher.removePath(str(doc.path))

    def _on_file_changed(self, path: str) -> None:
        self._changed.add(Path(path))
        self.reload_timer.start()  # 여러 번 연달아 와도 한 번만 처리

    def _reload_changed(self) -> None:
        if self._asking_reload:  # 묻는 창이 떠 있는 동안 온 변경은 창을 닫은 뒤 처리
            self.reload_timer.start()
            return
        changed, self._changed = self._changed, set()
        for path in changed:
            for doc in [d for d in self.docs if d.path == path]:
                self._check_reload(doc)

    def _check_reload(self, doc: Doc) -> None:
        """파일이 정말 바뀌었으면 목록에 ↻ 표시를 하고 [새로 불러오기](F5)를 켠다(자동으로 다시 읽기가 켜져 있으면 바로 읽음)."""
        stamp = file_stamp(doc.path)
        if stamp is None:  # 지워졌거나 옮겨졌다(목록에는 남겨 둔다 — 저장하면 다시 생긴다)
            self.statusBar().showMessage(f"파일이 지워졌거나 옮겨졌습니다: {doc.path}", 8000)
            return
        self._watch(doc)  # 지우고 새로 쓰는 방식으로 저장하는 프로그램이 있어 다시 건다
        if stamp == doc.stamp:
            return
        doc.stamp = stamp
        if not doc.view_only:
            try:
                text, _enc, _newline = read_text(doc.path)
            except OSError:
                return
            if text == doc.saved_text:  # 시각만 바뀜(내용 같음)
                return
        if self.auto_reload_action.isChecked():
            self._reload_doc(doc)
            return
        doc.changed_outside = True
        self._refresh_item(doc)
        self.statusBar().showMessage(f"다른 프로그램에서 바뀌었습니다: {doc.name} — 새로 불러오기(F5)", 8000)

    def reload_current(self) -> None:
        """[새로 불러오기](F5): 지금 보는 파일이 밖에서 바뀌었으면 파일에서 다시 읽는다."""
        if self.current is not None and self.current.changed_outside:
            self._reload_doc(self.current)

    def _on_auto_reload_toggled(self, on: bool) -> None:
        self.settings.setValue("autoReload", on)
        if on:  # 켜는 순간 기다리던 파일도 다시 읽는다
            for doc in [d for d in self.docs if d.changed_outside]:
                self._reload_doc(doc)

    def _reload_doc(self, doc: Doc) -> None:
        """파일에서 다시 읽는다. 여기서 고치고 저장하지 않은 내용이 있으면 먼저 묻는다."""
        if doc.view_only:
            doc.changed_outside = False
            if doc.kind in ("hwp", "office"):  # 바뀐 HWP·Office는 다시 마크다운으로 바꾼다
                doc.office_pdf = None  # 원본 모양 PDF도 다시 만든다
                try:
                    text, doc.base_override = self._load_converted(doc.path)
                except Exception as e:  # noqa: BLE001
                    QMessageBox.warning(self, "새로 불러오기", f"{doc.path}\n{e}")
                    return
                self._reloading = True
                try:
                    self._replace_text(doc, text, "", "\n")
                finally:
                    self._reloading = False
            if doc is self.current:
                self._show_pdf(doc.path, reload=True) if doc.is_pdf else self.render_preview()
            self._refresh_item(doc)
            kind_name = {"pdf": "PDF", "image": "그림", "office": "Office 파일"}.get(doc.kind, "HWP")
            self.statusBar().showMessage(f"{kind_name}을 새로 불러왔습니다: {doc.name}", 5000)
            return
        try:
            text, enc, newline = read_text(doc.path)
        except OSError as e:
            QMessageBox.warning(self, "새로 불러오기", f"{doc.path}\n{e}")
            return
        if doc.dirty and text != doc.qdoc.toPlainText():
            self._asking_reload = True
            try:
                r = QMessageBox.question(
                    self,
                    "파일이 바뀜",
                    f"{doc.name}\n다른 프로그램에서 파일이 바뀌었습니다.\n\n"
                    "다시 읽을까요? (여기서 고치고 저장하지 않은 내용은 사라집니다 — Ctrl+Z로 되돌릴 수 있음)",
                )
            finally:
                self._asking_reload = False
            if r != QMessageBox.StandardButton.Yes:
                return  # ↻ 표시는 남겨 둔다(나중에 F5로 다시 읽을 수 있게)
        doc.changed_outside = False
        doc.stamp = file_stamp(doc.path)
        old = doc.qdoc.toPlainText()
        self._reloading = True
        try:
            self._replace_text(doc, text, enc, newline)
        finally:
            self._reloading = False
        doc.changed_lines = changed_lines(old, text)
        doc.reloaded = doc.reloaded or text != old  # 자동으로 다시 읽어도 목록에 ↻가 남아 바뀐 파일임을 안다
        self._refresh_item(doc)
        if doc is self.current:
            self._show_changes()
            self.render_preview()
        self._apply_sort()  # '고친 시각' 정렬이면 자리가 바뀐다
        n = len(doc.changed_lines)
        self.statusBar().showMessage(
            f"파일을 새로 불러왔습니다: {doc.name}" + (f" — 바뀐 줄 {n}개를 파란색으로 표시" if n else ""), 8000
        )

    def _on_doc_edited(self, doc: Doc) -> None:
        """여기서 고치기 시작하면(되돌리기 포함) 새로 불러온 표시(파란색)를 지운다 — 줄 번호가 어긋나므로."""
        if self._reloading or not doc.changed_lines:
            return
        doc.changed_lines = []
        if doc is self.current:
            self._show_changes()

    def _show_changes(self) -> None:
        """편집기에서 새로 불러와 바뀐 줄을 파란색으로 칠한다(뷰어는 render_preview가 칠함)."""
        sels = []
        doc = self.current
        if doc is not None and doc.changed_lines and not doc.is_pdf:
            fmt = QTextCharFormat()
            fmt.setBackground(QColor("#ddf4ff"))
            fmt.setForeground(QColor("#0550ae"))
            fmt.setProperty(QTextCharFormat.Property.FullWidthSelection, True)
            for n in doc.changed_lines:
                block = doc.qdoc.findBlockByNumber(n)
                if not block.isValid():
                    continue
                sel = QTextEdit.ExtraSelection()
                sel.format = fmt
                sel.cursor = QTextCursor(block)
                sels.append(sel)
        self.editor.setExtraSelections(sels)
        self.reviewed_action.setEnabled(bool(sels) or (doc is not None and doc.reloaded))
        self.changes_action.setEnabled(bool(sels))
        if self._change_list is not None and self._change_list.isVisible():
            self._fill_change_list()

    def mark_reviewed(self) -> None:
        """[검토완료]: 새로 불러와 바뀐 부분(파란색)을 다 봤다 — 편집기·뷰어 모두 보통 색으로."""
        doc = self.current
        if doc is None or not (doc.changed_lines or doc.reloaded):
            return
        doc.changed_lines = []
        doc.reloaded = False
        self._refresh_item(doc)
        self._show_changes()
        self.render_preview()
        self.statusBar().showMessage(f"비교 검토 완료: {doc.name}", 3000)

    def _replace_text(self, doc: Doc, text: str, enc: str, newline: str) -> None:
        """본문을 새 내용으로 갈아 끼운다. 되돌리기(Ctrl+Z)가 되고, 보던 위치·커서는 그대로."""
        is_cur = doc is self.current
        bar = self.editor.verticalScrollBar()
        top, pos = bar.value(), self.editor.textCursor().position()
        cur = QTextCursor(doc.qdoc)
        cur.select(QTextCursor.SelectionType.Document)
        cur.insertText(text)
        doc.saved_text, doc.encoding, doc.newline = text, enc, newline
        self._refresh_item(doc)
        if is_cur:
            c = self.editor.textCursor()
            c.setPosition(min(pos, doc.qdoc.characterCount() - 1))
            self.editor.setTextCursor(c)
            bar.setValue(top)
            self._update_status()

    # ---------- 저장·닫기 ----------
    def _write(self, doc: Doc, path: Path) -> bool:
        text = doc.qdoc.toPlainText()
        self._unwatch(doc)  # 내가 쓰는 것을 '다른 프로그램이 바꿈'으로 잡지 않게
        try:
            # CSV는 BOM을 붙인다 — 없으면 엑셀이 한글을 깨뜨려 연다
            enc = "utf-8-sig" if kind_of(path) in ("csv", "tsv") else "utf-8"
            path.write_text(text, encoding=enc, newline=doc.newline)
        except OSError as e:
            self._watch(doc)
            QMessageBox.warning(self, "저장 실패", f"{path}\n{e}")
            return False
        doc.path, doc.saved_text, doc.encoding = path.resolve(), text, "UTF-8"
        doc.stamp = file_stamp(doc.path)
        self._watch(doc)
        self._apply_sort()  # 이름·고친 시각이 바뀌었을 수 있다
        self.settings.setValue("lastDir", str(path.parent))
        self._refresh_item(doc)
        if doc is self.current:
            self.render_preview()  # 기준 폴더·종류(.txt→.md)가 바뀌었을 수 있다
            self._update_status()
        self.statusBar().showMessage(f"저장했습니다: {path}", 4000)
        return True

    @staticmethod
    def _kind_name(doc: Doc) -> str:
        return {"pdf": "PDF", "image": "그림 파일", "hwp": "HWP 파일", "office": "Office 파일"}.get(doc.kind, "이 파일")

    def save(self, doc: Doc) -> bool:
        if doc.view_only:
            extra = " MD로 바꾸면 고칠 수 있습니다." if doc.kind in ("hwp", "office") else ""
            self.statusBar().showMessage(f"{self._kind_name(doc)}은 보기만 하므로 저장할 것이 없습니다.{extra}", 5000)
            return True
        if doc.path and doc.is_text:
            # 텍스트 파일은 같은 이름의 .md로 저장하고, 그 뒤로는 .md가 원본이 된다(원래 .txt는 그대로 둔다)
            md = doc.path.with_suffix(".md")
            if md.exists() and not any(d is not doc and d.path == md.resolve() for d in self.docs):
                r = QMessageBox.question(self, "저장", f"{md.name} 파일이 이미 있습니다.\n덮어쓸까요?")
                if r != QMessageBox.StandardButton.Yes:
                    return False
            elif any(d is not doc and d.path == md.resolve() for d in self.docs):
                QMessageBox.warning(self, "저장", f"{md.name}이(가) 이미 목록에 열려 있습니다.\n'다른 이름으로 저장'을 쓰세요.")
                return False
            return self._write(doc, md)
        return self._write(doc, doc.path) if doc.path else self.save_as(doc)

    def save_as(self, doc: Doc) -> bool:
        if doc.view_only:
            self.statusBar().showMessage(f"{self._kind_name(doc)}은 다른 이름으로 저장할 수 없습니다(보기만).", 4000)
            return False
        if doc.path:
            start = str(doc.path.with_suffix(".md") if doc.is_text else doc.path)
        else:
            start = str(Path(self._last_dir()) / f"{doc.name}.md")
        path, _ = QFileDialog.getSaveFileName(self, "다른 이름으로 저장", start, SAVE_FILTER)
        return self._write(doc, Path(path)) if path else False

    def save_current(self) -> None:
        if self.current:
            self.save(self.current)

    def save_current_as(self) -> None:
        if self.current:
            self.save_as(self.current)

    def save_all(self) -> None:
        for d in [d for d in self.docs if d.dirty]:
            if not self.save(d):
                return

    def _confirm_discard(self, dirty: list[Doc]) -> bool:
        """저장 안 된 문서가 있으면 묻는다. 계속해도 되면 True."""
        if not dirty:
            return True
        names = "\n".join(f"  • {d.name}" for d in dirty)
        r = QMessageBox.question(
            self,
            "저장하지 않은 변경",
            f"저장하지 않은 문서가 있습니다.\n{names}\n\n저장할까요?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        )
        if r == QMessageBox.StandardButton.Cancel:
            return False
        if r == QMessageBox.StandardButton.Save:
            return all(self.save(d) for d in dirty)
        return True

    def _remove_doc(self, doc: Doc) -> None:
        self._unwatch(doc)
        self.docs.remove(doc)
        self._apply_sort()  # 빈 폴더 칸도 함께 치운다

    def close_checked(self) -> None:
        """[선택닫기] 버튼: 체크한 파일만 닫는다. 체크한 것이 없으면 아무것도 닫지 않고 알려 준다."""
        if not self._checked():
            self.statusBar().showMessage("닫을 파일을 목록에서 체크하세요.", 4000)
            return
        self.close_current()

    def close_current(self) -> None:
        """목록에서 닫기(Ctrl+W): 체크한 파일을 모두 닫는다. 체크한 것이 없으면 지금 보는 파일만."""
        targets = self._checked() or ([self.current] if self.current else [])
        if not targets or not self._confirm_discard([d for d in targets if d.dirty]):
            return
        self._close_docs(targets)

    def _close_docs(self, targets: list[Doc]) -> None:
        """문서들을 목록에서 닫는다(저장 여부는 묻지 않음 — 부르는 쪽이 먼저 확인)."""
        # 한꺼번에 지우고 목록은 한 번만 다시 그린다(하나씩 지우며 매번 다시 그리는 동안 프로그램이 죽는 일이 있었음)
        closing = {id(d) for d in targets}
        for doc in targets:
            self._unwatch(doc)
        self.docs = [d for d in self.docs if id(d) not in closing]
        if self.current is not None and id(self.current) in closing:
            self.current = None
        if not self.docs:
            self.new_file()  # 다 닫아도 프로그램은 그대로 — 새 문서를 하나 만든다
        else:
            self._apply_sort()
            if self.current is None:
                self.files.setCurrentItem(self.files.leaves()[0])
        for doc in targets:  # 편집기가 남은(또는 새) 문서로 옮겨 간 뒤에 닫은 문서의 편집 버퍼를 정리한다
            doc.qdoc.deleteLater()
        if len(targets) > 1:
            self.statusBar().showMessage(f"{len(targets)}개 파일을 목록에서 닫았습니다.", 4000)

    def closeEvent(self, e: QCloseEvent) -> None:  # noqa: N802
        if not self._confirm_discard([d for d in self.docs if d.dirty]):
            e.ignore()
            return
        if self._pdf2md is not None:  # 바꾸는 중인 스레드를 두고 닫으면 프로그램이 죽는다
            self._pdf2md.wait()
        for w in self._render_jobs:  # 뷰어 그리는 스레드도 마찬가지
            w.wait()
        self._save_session()
        try:
            autosave.clear(self._backup_dir)  # 정상 종료: 복구할 것이 없다
        except OSError:
            pass
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("splitter", self.splitter.saveState())
        e.accept()

    # ---------- 지난 파일 목록 기억·자동 백업 ----------
    def _settings_list(self, key: str) -> list[str]:
        v = self.settings.value(key, [])
        return [v] if isinstance(v, str) else [str(x) for x in (v or [])]  # 항목 1개는 str로 돌아오기도 한다

    def _save_session(self) -> None:
        self.settings.setValue("sessionFiles", [str(d.path) for d in self.docs if d.path])
        self.settings.setValue("sessionRoots", [str(r) for r in self.roots])
        self.settings.setValue("sessionCurrent", str(self.current.path) if self.current is not None and self.current.path else "")

    def _restore_session(self) -> None:
        """지난번에 끌 때 열어 둔 파일 목록을 다시 연다(경로만 기억해 두므로 메모리를 더 쓰지 않는다)."""
        if not self.restore_session_action.isChecked():
            return
        files = [p for p in self._settings_list("sessionFiles") if Path(p).is_file()]
        if not files:
            return
        self.roots = [Path(r) for r in self._settings_list("sessionRoots") if Path(r).is_dir()]
        self.open_paths(files)
        cur = str(self.settings.value("sessionCurrent", ""))
        doc = next((d for d in self.docs if d.path and str(d.path) == cur), None)
        if doc is not None and (item := self._item_of(doc)):
            self.files.setCurrentItem(item)

    def _write_backup(self) -> None:
        """30초마다: 저장 안 된 문서를 백업에 적어 두고, 갑자기 꺼졌을 때를 대비해 파일 목록도 기억한다."""
        self._save_session()
        dirty = [
            (str(d.path) if d.path else None, d.name, d.qdoc.toPlainText()) for d in self.docs if d.dirty and not d.view_only
        ]
        sig = hash(tuple(dirty))
        if sig == self._backup_sig:  # 지난 백업과 같으면 디스크를 건드리지 않는다
            return
        self._backup_sig = sig
        try:
            if dirty:
                autosave.write_snapshot(self._backup_dir, dirty)
            else:
                autosave.clear(self._backup_dir)
        except OSError:
            pass  # 백업이 안 돼도 프로그램은 계속

    def offer_recovery(self) -> None:
        """켤 때: 백업이 남아 있으면 지난 실행이 제대로 끝나지 않은 것 — 복구할지 묻는다."""
        entries = autosave.read_snapshot(self._backup_dir)
        if not entries:
            return
        names = "\n".join(f"  • {e['name']}" for e in entries[:10]) + ("\n  ..." if len(entries) > 10 else "")
        r = QMessageBox.question(
            self,
            "저장하지 않은 내용 복구",
            "지난번에 프로그램이 제대로 닫히지 않았습니다.\n저장하지 않았던 내용이 백업에 남아 있습니다.\n"
            f"{names}\n\n복구할까요? (복구한 내용은 저장(Ctrl+S)해야 파일에 적힙니다)",
        )
        if r == QMessageBox.StandardButton.Yes:
            for e in entries:
                self._recover_doc(e)
        try:
            autosave.clear(self._backup_dir)
        except OSError:
            pass
        self._backup_sig = None

    def _recover_doc(self, e: dict) -> None:
        """백업 하나를 목록에 되살린다. 원본 파일이 있으면 그 문서에 백업 본문을 끼워 넣는다(저장은 사용자가)."""
        path = Path(e["path"]) if e.get("path") else None
        doc = next((d for d in self.docs if path is not None and d.path == path), None)
        if doc is None and path is not None and path.is_file():
            self.open_paths([str(path)])
            doc = next((d for d in self.docs if d.path == path), None)
        if doc is None:  # 원본이 지워졌거나 저장한 적 없는 새 문서 → 새 문서로 올린다
            self.untitled_count += 1
            doc = Doc(path=None, untitled_no=self.untitled_count)
            self._add_doc(doc)
        if doc.qdoc.toPlainText() != e["text"]:
            cur = QTextCursor(doc.qdoc)
            cur.select(QTextCursor.SelectionType.Document)
            cur.insertText(e["text"])  # 되돌리기(Ctrl+Z)가 되게 끼워 넣는다
        self._refresh_item(doc)

    # ---------- 뷰어 ----------
    def _wire_preview_page(self) -> None:
        p = self.preview_page
        p.openMarkdown.connect(lambda path: self.open_paths([path]))
        p.scrolled.connect(self._on_preview_scrolled)
        p.yChanged.connect(self._on_preview_y)
        p.edited.connect(self._on_viewer_edit)
        p.editLost.connect(self._on_viewer_edit_lost)
        p.history.connect(self._do_history)
        p.escPressed.connect(lambda: self.fullscreen_action.setChecked(False))
        p.recycleReady.connect(self._on_recycle_ready)
        p.pageBreak.connect(self._on_page_break)

    def _load_preview_shell(self) -> None:
        self.preview.setHtml(
            page("<div id='content'></div>", script=PREVIEW_JS, with_mermaid=True),
            QUrl.fromLocalFile(str(Path.home()) + "/"),
        )

    def _on_recycle_ready(self, y: float) -> None:
        """뷰어 수정을 원본에 다 넣었다: 방금 보던 위치를 적어 두고 새로 만든다."""
        if self.current is not None and self._shown_doc is self.current:
            self.current.view_y = y
        self._recycle_preview()

    def _recycle_preview(self) -> None:
        """뷰어 프로세스가 너무 커졌다: 페이지를 새로 만들어 비운다. 다 읽히면 지금 문서를 보던 위치로 다시 그린다."""
        self._recycling = False
        old = self.preview_page
        self._preview_ready = False
        self._shown_doc = None  # 새 페이지에서는 문서에 적어 둔 읽던 위치(view_y)로 간다
        self.preview_page = PreviewPage(self.preview)
        self._wire_preview_page()
        self.preview.setPage(self.preview_page)
        old.deleteLater()
        self._load_preview_shell()
        self.statusBar().showMessage("뷰어가 메모리를 많이 써서 새로 그렸습니다.", 5000)

    def _on_preview_loaded(self, ok: bool) -> None:
        self._preview_ready = ok
        self._on_toc_toggled(self.toc_action.isChecked(), save=False)
        self.render_preview()

    def _on_source_toggled(self, on: bool) -> None:
        self.settings.setValue("showSource", on)
        if not on:
            sizes = self.splitter.sizes()
            if sizes[1] > 0:
                self._sizes_with_source = sizes  # 다시 켤 때 폭을 되돌리려고 기억
            self.editor.setVisible(False)
            self._last_pane = "preview"  # 원본이 숨으면 서식 버튼은 뷰어 선택을 쓴다
            self.preview.setFocus()
        else:
            self.editor.setVisible(True)
            sizes = getattr(self, "_sizes_with_source", None)
            if not sizes:  # 기억이 없으면 원본·뷰어 반반
                total = sum(self.splitter.sizes())
                left = self.splitter.sizes()[0]
                sizes = [left, (total - left) // 2, (total - left) // 2]
            self.splitter.setSizes(sizes)
            self.sync_scroll()
        self.statusBar().showMessage("소스 켬" if on else "소스 끔 — 뷰어만 봅니다 (다시 켜려면 '소스' 버튼)", 3000)

    # ---------- 그림 슬라이드·전체 화면 ----------
    def show_slides(self) -> None:
        d = self.current
        if d is None or not self._preview_ready or d.is_pdf or d.is_text:
            self.statusBar().showMessage("그림 슬라이드는 마크다운 문서에서 볼 수 있습니다.", 4000)
            return

        def opened(n) -> None:
            if n:
                self.preview.setFocus()  # 화살표·Esc가 슬라이드로 가게
                self.statusBar().showMessage(f"그림 {n}장 — ← → 넘기기, Esc 닫기, F11 전체 화면", 5000)
            else:
                self.statusBar().showMessage("이 문서에는 그림이 없습니다.", 4000)

        self.preview_page.runJavaScript("openSlides(0)", 0, opened)

    def _on_fullscreen_toggled(self, on: bool) -> None:
        """뷰어만 화면 가득. 숨긴 칸·창 크기는 끌 때 그대로 돌아온다."""
        panes = (self.menuBar(), self.statusBar(), self.format_bar, self.files, *self.findChildren(QToolBar, "toolbar"))
        if on:
            self._before_full = (self.isMaximized(), self.splitter.saveState(), self.editor.isVisible())
            for w in (*panes, self.editor):
                w.setVisible(False)
            self.showFullScreen()
            self.preview.setFocus()
        else:
            maximized, state, editor_on = getattr(self, "_before_full", (False, None, True))
            for w in panes:
                w.setVisible(True)
            self.editor.setVisible(editor_on)
            self.showMaximized() if maximized else self.showNormal()
            if state is not None:
                self.splitter.restoreState(state)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() == Qt.Key.Key_Escape and self.fullscreen_action.isChecked():
            self.fullscreen_action.setChecked(False)
            return
        super().keyPressEvent(e)

    def _on_toc_toggled(self, on: bool, save: bool = True) -> None:
        if save:
            self.settings.setValue("toc", on)
        if self._preview_ready:
            self.preview_page.runJavaScript(f"setToc({'true' if on else 'false'});")

    def _on_a4_toggled(self, on: bool) -> None:
        self.settings.setValue("a4Guide", on)
        self.render_preview()

    def _on_text_changed(self) -> None:
        if self._viewer_editing:  # 뷰어에서 고친 글이 원본에 들어가는 중: 뷰어는 이미 그 모습이다
            return
        if self.current is not None:  # 큰 문서는 조금 더 기다렸다 그린다(타자 중 매번 전체를 만드는 부담을 줄임)
            self.render_timer.setInterval(render_delay(self.current.qdoc.characterCount()))
        self.render_timer.start()

    def render_preview(self) -> None:
        if self.current is not None and self.current.is_pdf:
            self._show_pdf(self.current.path)
            return
        if self.current is not None and self.current.kind == "office" and self.office_original_action.isChecked():
            if self.current.office_pdf is not None and self.current.office_pdf.exists():
                self._show_pdf(self.current.office_pdf)
                return
            self._make_office_pdf(self.current)  # 만드는 동안은 글·표 보기로 보여 준다
        self.viewer_stack.setCurrentWidget(self.preview)
        if not self._preview_ready or self.current is None:
            return
        self._render_seq += 1  # 더 새 요청이 생기면 아직 그리는 중이던 결과는 버린다
        if self.current.is_text:  # 텍스트 파일은 원본 창에만 — 저장하면 .md가 되어 뷰어에 나온다
            md_name = self.current.path.with_suffix(".md").name
            body = (
                "<div style='color:#59636e;margin-top:40px;text-align:center'>"
                "<p>텍스트 파일(.txt)은 왼쪽 원본 창에만 보입니다.</p>"
                f"<p><b>저장</b>(Ctrl+S)하면 같은 이름의 <b>{html.escape(md_name)}</b>로 저장되고,<br>"
                "그때부터 그 .md 파일이 원본이 되어 이 뷰어에 나타납니다.</p></div>"
            )
        elif self.current.is_image:
            # 밖에서 바뀐 그림이 새로 읽히게 고친 시각을 주소에 붙인다
            stamp = file_stamp(self.current.path)
            body = render_image(self.current.path.name, self.current.base_dir, int((stamp or (0, 0))[0] * 1000))
        else:
            text = self.current.qdoc.toPlainText()
            if len(text) > RENDER_BG_CHARS:  # 큰 문서: 화면 밖 스레드에서 만든다
                worker = RenderWorker(self._render_seq, text, self.current.base_dir, self.current.kind, self)
                worker.done.connect(self._on_rendered)
                worker.finished.connect(lambda w=worker: self._render_finished(w))
                self._render_jobs.append(worker)
                worker.start()
                return
            body = render_any(text, self.current.base_dir, self.current.kind)
        self._send_body(body)

    def _on_rendered(self, seq: int, body: str) -> None:
        """화면 밖 스레드가 만든 본문. 그 사이 더 새 요청이 생겼으면(글을 더 고침·다른 파일로 감) 버린다."""
        if seq == self._render_seq and self.current is not None and self._preview_ready:
            self._send_body(body)

    def _render_finished(self, worker: RenderWorker) -> None:
        if worker in self._render_jobs:
            self._render_jobs.remove(worker)
        worker.deleteLater()

    def _send_body(self, body: str) -> None:
        if self._recycling:  # 새로 만들 준비 중: 다 읽히면(_on_preview_loaded) 다시 그린다
            return
        # 새로 만든 뒤 첫 그리기는 재지 않는다(문서 하나로 한도를 넘으면 끝없이 새로 만들게 되므로)
        if self._shown_doc is not None and process_private_mb(self.preview_page.renderProcessPid()) > PREVIEW_MEM_LIMIT_MB:
            self._recycling = True  # 아직 원본에 안 보낸 뷰어 수정을 먼저 보내게 한다 → _on_recycle_ready
            self.preview_page.runJavaScript("prepareRecycle()")
            return
        lines = self.current.qdoc.blockCount()
        changed = json.dumps(self.current.changed_lines)
        guide = "true" if self.a4_action.isChecked() and not self.current.is_text else "false"
        grab = "true" if self.current.kind == "md" and not self.current.view_only else "false"  # 쪽 선을 끌어 쪽 나눔
        # 다른 문서로 옮겨 왔으면 그 문서에서 읽던 위치로(처음 여는 문서는 맨 위), 같은 문서를 다시 그릴 때는 그대로
        y = "null" if self._shown_doc is self.current else json.dumps(self.current.view_y)
        editable = "true" if self._viewer_editable() else "false"
        self._shown_doc = self.current
        self.preview_page.runJavaScript(
            f"setGuide({guide}, {json.dumps(self.current.name)}, {grab}); editOn = {editable}; "
            f"setContent({json.dumps(body)}, {lines}, {changed}, {y});"
        )
        if len(body) > 100_000:  # 버린 본문을 바로 치운다(안 하면 수 GB까지 쌓임). 문서 스크립트가 닿지 않는 세계에서
            page_ = self.preview_page
            QTimer.singleShot(
                300, lambda: page_.runJavaScript("typeof gc === 'function' && gc()", QWebEngineScript.ScriptWorldId.ApplicationWorld)
            )
        self.sync_scroll()

    def _show_pdf(self, path: Path, reload: bool = False) -> None:
        """뷰어 자리에 PDF 보기를 띄운다. 같은 파일이면 다시 읽지 않는다(보던 쪽 유지)."""
        self.viewer_stack.setCurrentWidget(self.pdf_view)
        if reload or self._pdf_shown != path:
            self._pdf_shown = path
            url = QUrl.fromLocalFile(str(path))
            if reload:  # 같은 주소는 캐시를 쓸 수 있어 뒤에 표를 붙여 새로 읽힌다
                url.setQuery(f"r={int((file_stamp(path) or (0, 0))[0] * 1000)}")
            self.pdf_view.load(url)

    # ---------- 글자색·그림 넣기 ----------
    def _pick_color(self) -> None:
        c = QColorDialog.getColor(QColor("#cf222e"), self, "글자색 고르기")
        if c.isValid():
            self.apply_format(lambda t, s, e: set_color(t, s, e, c.name()))

    def insert_images(self) -> None:
        """그림 파일을 골라 커서 자리에 ![이름](경로)로 넣는다. 여러 개면 한 줄에 하나씩."""
        doc = self.current
        if doc is None or doc.view_only:
            self.statusBar().showMessage("보기 전용 파일에는 그림을 넣을 수 없습니다.", 4000)
            return
        start = str(doc.path.parent) if doc.path else self._last_dir()
        files, _ = QFileDialog.getOpenFileNames(
            self, "넣을 그림 고르기", start, "그림 (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg);;모든 파일 (*)"
        )
        if not files:
            return
        base = str(doc.path.parent) if doc.path else None
        links = [image_link(str(Path(f)), base) for f in files]
        block = "\n\n".join(links)  # 그림마다 자기 문단 — 앞뒤 글과도 빈 줄로 띄운다(붙으면 링크 글자로 보일 수 있음)
        self.apply_format(lambda t, s, e: insert_block(t, s, e, block))
        if doc.path is None:
            self.statusBar().showMessage("새 문서라 그림을 전체 경로(C:/...)로 넣었습니다 — 저장한 뒤 넣으면 상대 경로로 들어갑니다.", 6000)

    # ---------- 바뀐 곳 목록 ----------
    def show_change_list(self) -> None:
        """새로 불러와 바뀐 줄을 작은 창에 늘어놓는다. 누르면 원본(동시보기면 뷰어도)이 그 줄로 간다."""
        if self._change_list is None:
            dlg = QDialog(self)
            dlg.setWindowTitle("바뀐 곳 목록")
            dlg.resize(460, 380)
            lst = QListWidget(dlg)
            lst.itemClicked.connect(self._goto_change)
            lst.itemActivated.connect(self._goto_change)
            box = QVBoxLayout(dlg)
            box.addWidget(QLabel("새로 불러와 바뀐 줄입니다. 누르면 그 줄로 갑니다."))
            box.addWidget(lst)
            close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            close.rejected.connect(dlg.close)
            box.addWidget(close)
            dlg.list = lst
            self._change_list = dlg
        self._fill_change_list()
        self._change_list.show()
        self._change_list.raise_()

    def _fill_change_list(self) -> None:
        lst = self._change_list.list
        lst.clear()
        doc = self.current
        lines = sorted(doc.changed_lines) if doc is not None else []
        self._change_list.setWindowTitle(f"바뀐 곳 목록 — {doc.name if doc else ''} ({len(lines)}줄)")
        for n in lines:
            block = doc.qdoc.findBlockByNumber(n)
            text = block.text().strip() if block.isValid() else ""
            it = QListWidgetItem(f"{n + 1}줄   {text[:80] or '(빈 줄)'}")
            it.setData(Qt.ItemDataRole.UserRole, n)
            lst.addItem(it)
        if not lines:
            lst.addItem("바뀐 줄이 없습니다.")

    def _goto_change(self, item: QListWidgetItem) -> None:
        n = item.data(Qt.ItemDataRole.UserRole)
        if n is None or self.current is None:
            return
        block = self.current.qdoc.findBlockByNumber(int(n))
        if not block.isValid():
            return
        cur = QTextCursor(block)
        self.editor.setTextCursor(cur)
        self.editor.centerCursor()
        if self.sync_action.isChecked():
            self.sync_scroll()
        else:  # 동시보기가 꺼져 있어도 뷰어를 그 줄로 옮긴다(원본을 숨긴 경우 등)
            self.preview_page.runJavaScript(f"scrollToLine({int(n)}, false);")

    # ---------- 뷰어에서 편집 → 원본 자동 반영 ----------
    def _viewer_editable(self) -> bool:
        d = self.current
        return bool(self.viewer_edit_action.isChecked() and d is not None and d.kind == "md" and not d.view_only)

    def _on_viewer_edit_toggled(self, on: bool) -> None:
        self.settings.setValue("viewerEdit", on)
        self.preview_page.runJavaScript(f"setEditable({'true' if self._viewer_editable() else 'false'});")
        if on and self.current is not None and not self._viewer_editable():
            self.statusBar().showMessage("뷰어 편집은 마크다운 문서에서만 됩니다(이 파일은 보기 전용이거나 표 보기).", 5000)
        else:
            self.statusBar().showMessage(
                "뷰어 편집 켬 — 오른쪽 뷰어에서 고치면 왼쪽 원본에 자동으로 들어갑니다." if on else "뷰어 편집 끔", 4000
            )
        if on:
            self.preview.setFocus()
        else:
            self.render_preview()  # 고치며 생긴 모양을 원본 기준으로 다시 그린다

    def _on_viewer_edit(self, data: dict) -> None:
        """뷰어에서 고친 블록을 원본(편집기)에 넣는다. 되돌리기(Ctrl+Z)가 되고 뷰어는 다시 그리지 않는다."""
        doc = self.current
        start, nxt = int(data.get("start", 0)), int(data.get("next", -1))
        if doc is None or not self._viewer_editable():
            self.preview_page.runJavaScript(f"editApplied({start}, {nxt}, 0);")
            return
        text = doc.qdoc.toPlainText()
        s, e, repl, delta = viewer_edit(text, start, nxt, str(data.get("md0", "")), str(data.get("md1", "")))
        if s != e or repl:
            cur = QTextCursor(doc.qdoc)
            cur.setPosition(py_to_q(text, s))
            cur.setPosition(py_to_q(text, e), QTextCursor.MoveMode.KeepAnchor)
            self._viewer_editing = True
            try:
                cur.insertText(repl)
            finally:
                self._viewer_editing = False
        self.preview_page.runJavaScript(f"editApplied({start}, {nxt}, {delta});")

    def _on_viewer_edit_lost(self) -> None:
        self.statusBar().showMessage("고친 자리를 찾지 못해 원본 기준으로 다시 그렸습니다 — 방금 지운 내용을 확인하세요.", 6000)
        self.render_preview()

    # ---------- 되돌리기·다시 하기(원본·뷰어 공통 이력) ----------
    def _update_history_buttons(self) -> None:
        d = self.current
        ok = d is not None and not d.view_only
        self.undo_action.setEnabled(bool(ok and d.qdoc.isUndoAvailable()))
        self.redo_action.setEnabled(bool(ok and d.qdoc.isRedoAvailable()))

    def history_clicked(self, kind: str) -> None:
        """도구 줄·메뉴의 [되돌리기]·[다시 하기]. 뷰어 편집 중이면 아직 안 보낸 수정을 먼저 보낸 뒤 한다."""
        if self._viewer_editable():
            self.preview_page.runJavaScript(f"requestHistory('{kind}');")
        else:
            self._do_history(kind)

    def _do_history(self, kind: str) -> None:
        d = self.current
        if d is None or d.view_only:
            return
        (d.qdoc.undo if kind == "undo" else d.qdoc.redo)()
        self._update_history_buttons()  # 바뀐 글은 뷰어가 원본 기준으로 다시 그린다(_on_text_changed)

    def _set_text_minimal(self, doc: Doc, new: str) -> None:
        """본문을 new로 바꾸되 달라진 토막만 고친다(되돌리기 한 번에 취소, 커서·스크롤 덜 흔들림)."""
        old = doc.qdoc.toPlainText()
        a = 0
        while a < min(len(old), len(new)) and old[a] == new[a]:
            a += 1
        b = 0
        while b < min(len(old), len(new)) - a and old[len(old) - 1 - b] == new[len(new) - 1 - b]:
            b += 1
        cur = QTextCursor(doc.qdoc)
        cur.setPosition(py_to_q(old, a))
        cur.setPosition(py_to_q(old, len(old) - b), QTextCursor.MoveMode.KeepAnchor)
        cur.insertText(new[a : len(new) - b])

    # ---------- 뷰어 오른쪽 클릭: 복사·되돌리기·그림 삭제 ----------
    def _preview_menu(self, pos: QPoint) -> None:
        z = self.preview.zoomFactor() or 1.0
        self.preview_page.runJavaScript(
            f"imageAt({pos.x() / z}, {pos.y() / z})", 0, lambda info: self._show_preview_menu(pos, info or "")
        )

    def _show_preview_menu(self, pos: QPoint, info: str) -> None:
        menu = QMenu(self)
        d = self.current
        editable_doc = d is not None and d.kind == "md" and not d.view_only
        if editable_doc:
            menu.addAction(icons.get("undo"), "되돌리기 (Ctrl+Z)", lambda: self.history_clicked("undo")).setEnabled(self.undo_action.isEnabled())
            menu.addAction(icons.get("redo"), "다시 하기 (Ctrl+Y)", lambda: self.history_clicked("redo")).setEnabled(self.redo_action.isEnabled())
            menu.addSeparator()
        menu.addAction("복사 (Ctrl+C)", lambda: self.preview_page.triggerAction(QWebEnginePage.WebAction.Copy))
        menu.addAction("모두 선택 (Ctrl+A)", lambda: self.preview_page.triggerAction(QWebEnginePage.WebAction.SelectAll))
        if info and editable_doc:
            data = json.loads(info)
            menu.addSeparator()
            menu.addAction(icons.get("delete"), "그림 삭제(문서에서 빼기)", lambda: self.delete_image(data, with_file=False))
            menu.addAction("그림 삭제 + 그림 파일도 휴지통으로...", lambda: self.delete_image(data, with_file=True))
        elif d is not None and d.is_image and d.path is not None:
            menu.addSeparator()
            menu.addAction(icons.get("delete"), "이 그림 파일 삭제(휴지통으로)...", lambda: self.delete_files([d]))
        menu.exec(self.preview.mapToGlobal(pos))

    def _image_file(self, doc: Doc, target: str) -> Path | None:
        """그림 경로 글(상대 경로·file:/// 주소) → 실제 파일. 인터넷 주소면 None."""
        if not target:
            return None
        if target.lower().startswith("file:"):
            return Path(QUrl(target).toLocalFile())
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) and not re.match(r"^[a-zA-Z]:[\\/]", target):
            return None  # http: 등
        base = doc.base_dir
        f = Path(unquote(target))
        return f if f.is_absolute() else (base / f if base else None)

    def delete_image(self, data: dict, with_file: bool = False) -> None:
        """뷰어에서 오른쪽 클릭한 그림을 원본에서 뺀다(Ctrl+Z로 되살림). with_file이면 그림 파일도 휴지통으로."""
        doc = self.current
        if doc is None or doc.view_only or doc.kind != "md":
            return
        text = doc.qdoc.toPlainText()
        r = remove_image(text, int(data.get("start", 0)), int(data.get("next", -1)), int(data.get("ordinal", 0)))
        if r is None:
            self.statusBar().showMessage("원본에서 그 그림을 찾지 못했습니다 — 원본 창에서 지워 주세요.", 6000)
            return
        new, removed = r
        target = image_target(removed)
        img_file = self._image_file(doc, target) if with_file else None
        if with_file:
            if img_file is None or not img_file.exists():
                QMessageBox.information(self, "그림 삭제", f"그림 파일을 찾지 못했습니다(인터넷 그림이거나 이미 없음):\n{target}\n\n문서에서만 뺍니다.")
                img_file = None
            else:
                others = [m for m in re.finditer(re.escape(target), new)]
                warn = f"\n\n※ 이 문서의 다른 곳({len(others)}곳)에서도 같은 그림을 씁니다 — 그 자리는 그림이 안 보이게 됩니다." if others else ""
                ok = QMessageBox.question(
                    self, "그림 삭제",
                    f"문서에서 그림을 빼고, 그림 파일도 휴지통으로 보낼까요?\n\n{img_file}{warn}\n\n파일은 휴지통에서 되살릴 수 있습니다.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
                )
                if ok != QMessageBox.StandardButton.Yes:
                    return
        self._set_text_minimal(doc, new)
        msg = f"그림을 문서에서 뺐습니다: {target or removed} — 되돌리기(Ctrl+Z)로 되살릴 수 있습니다."
        if img_file is not None:
            res = QFile.moveToTrash(str(img_file))
            if (res[0] if isinstance(res, tuple) else bool(res)):
                msg = f"그림을 문서에서 빼고 파일을 휴지통으로 보냈습니다: {img_file.name}"
            else:
                QMessageBox.warning(self, "그림 삭제", f"그림 파일을 지우지 못했습니다(다른 프로그램이 쓰는 중일 수 있음).\n{img_file}")
        self.statusBar().showMessage(msg, 6000)

    def _on_page_break(self, line: int, add: bool) -> None:
        """A4 쪽 선에서: 끌어 놓은 문단 앞에 쪽 나눔을 넣거나, 두 번 누른 쪽 나눔을 뺀다(Ctrl+Z로 되돌림)."""
        doc = self.current
        if doc is None or doc.view_only or doc.kind != "md":
            return
        text = doc.qdoc.toPlainText()
        new = insert_page_break(text, line) if add else remove_page_break(text, line)
        if new is None:
            self.statusBar().showMessage("원본에서 그 쪽 나눔을 찾지 못했습니다 — 원본 창에서 지워 주세요.", 6000)
            return
        self._set_text_minimal(doc, new)
        self.statusBar().showMessage(
            "쪽 나눔을 넣었습니다 — 그 문단부터 다음 쪽에서 인쇄됩니다(되돌리기 Ctrl+Z)." if add else "쪽 나눔을 뺐습니다(되돌리기 Ctrl+Z).",
            6000,
        )

    def _on_preview_y(self, y: float) -> None:
        """뷰어 스크롤 위치를 지금 문서에 적어 둔다(다른 문서를 보다 돌아오면 여기로)."""
        if self.current is not None and self._shown_doc is self.current:
            self.current.view_y = y

    # ---------- 워드·PPT·엑셀 원본 모양 보기(MS Office로 PDF) ----------
    def _on_office_original_toggled(self, on: bool) -> None:
        self.settings.setValue("officeOriginal", on)
        self._pdf_shown = None
        self.render_preview()
        self.statusBar().showMessage(
            "워드·PPT·엑셀을 MS Office로 원본 모양으로 봅니다(파일마다 처음 몇 초)." if on else "워드·PPT·엑셀을 글·표 중심으로 가볍게 봅니다.",
            5000,
        )

    def _make_office_pdf(self, doc: Doc) -> None:
        if doc.path is None or doc.path in self._office_jobs:
            return
        out = self._cache_dir(doc.path) / f"{doc.path.stem}.pdf"
        if out.exists():  # 같은 판을 전에 만들어 둔 것
            doc.office_pdf = out
            QTimer.singleShot(0, self.render_preview)
            return
        worker = OfficePdfWorker(doc.path, out, self)
        worker.done.connect(self._on_office_pdf_done)
        worker.finished.connect(worker.deleteLater)
        self._office_jobs[doc.path] = worker
        self.statusBar().showMessage(f"MS Office로 원본 모양을 만드는 중입니다... {doc.name} (그동안 글·표로 보여 줍니다)")
        worker.start()

    def _on_office_pdf_done(self, src: Path, out: Path, err) -> None:
        self._office_jobs.pop(src, None)
        if err:
            self.statusBar().showMessage(f"원본 모양으로 보지 못했습니다: {src.name} — 글·표로 보여 줍니다", 8000)
            if not self._office_warned:
                self._office_warned = True
                QMessageBox.information(
                    self, "원본 모양으로 보기",
                    f"{src.name}\n\nMS Office로 PDF를 만들지 못했습니다.\n{err}\n\n"
                    "글·표·그림만 뽑아 보여 줍니다. (보기 메뉴에서 '원본 모양으로 보기'를 끌 수 있습니다)",
                )
            return
        for d in self.docs:
            if d.path == src:
                d.office_pdf = out
        self.statusBar().showMessage(f"원본 모양으로 보여 줍니다: {src.name}", 4000)
        if self.current is not None and self.current.path == src and self.office_original_action.isChecked():
            self.render_preview()

    # ---------- 파일 삭제(휴지통으로) ----------
    def delete_files(self, targets: list[Doc] | None = None) -> None:
        """체크한 파일(없으면 지금 보는 파일)을 휴지통으로 보내고 목록에서 닫는다."""
        if not targets:
            targets = self._checked() or ([self.current] if self.current else [])
        targets = [d for d in targets if d.path is not None and d.path.exists()]
        if not targets:
            self.statusBar().showMessage("지울 파일이 없습니다(저장하지 않은 새 문서는 목록에서 닫으세요).", 4000)
            return
        names = "\n".join(f"  • {d.path}" for d in targets[:15]) + ("\n  ..." if len(targets) > 15 else "")
        dirty = [d for d in targets if d.dirty]
        warn = "\n\n저장하지 않은 내용이 있는 파일도 있습니다 — 그 내용은 사라집니다." if dirty else ""
        r = QMessageBox.question(
            self, "파일 삭제",
            f"{len(targets)}개 파일을 휴지통으로 보낼까요?\n\n{names}{warn}\n\n휴지통에서 되살릴 수 있습니다.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if r != QMessageBox.StandardButton.Yes:
            return
        done, fail = [], []
        for d in targets:
            self._unwatch(d)
            ok = QFile.moveToTrash(str(d.path))
            ok = ok[0] if isinstance(ok, tuple) else bool(ok)
            (done if ok else fail).append(d)
            if not ok:
                self._watch(d)
        if done:
            for d in done:
                d.saved_text = d.qdoc.toPlainText()  # 닫을 때 저장하겠냐고 묻지 않게
            self._close_docs(done)
            self.statusBar().showMessage(f"{len(done)}개 파일을 휴지통으로 보냈습니다.", 5000)
        if fail:
            QMessageBox.warning(
                self, "파일 삭제",
                "지우지 못한 파일이 있습니다(다른 프로그램이 쓰는 중일 수 있음).\n\n" + "\n".join(str(d.path) for d in fail),
            )

    def sync_scroll(self) -> None:
        """편집기 → 뷰어 (동시보기가 켜져 있을 때만)."""
        if self._preview_ready and self.sync_action.isChecked() and not self._from_preview:
            at_end = "true" if self.editor.at_end() else "false"
            self.preview_page.runJavaScript(f"scrollToLine({self.editor.top_line()}, {at_end});")

    def _on_preview_scrolled(self, line: float, at_end: bool) -> None:
        """뷰어 → 편집기 (동시보기가 켜져 있을 때만)."""
        if not self.sync_action.isChecked() or self.current is None:
            return
        bar = self.editor.verticalScrollBar()
        self._from_preview = True
        try:
            if at_end:
                bar.setValue(bar.maximum())
            else:
                block = self.current.qdoc.findBlockByNumber(int(line))
                if block.isValid():
                    bar.setValue(block.firstLineNumber())  # 편집기 스크롤 값은 화면 줄 단위
        finally:
            self._from_preview = False

    def _on_sync_toggled(self, on: bool) -> None:
        self.settings.setValue("syncScroll", on)
        self.statusBar().showMessage("동시보기 켬 — 원본과 뷰어가 함께 움직입니다." if on else "동시보기 끔", 3000)
        if on:
            self.sync_scroll()  # 켜는 순간 뷰어를 편집기 위치로 맞춘다

    # ---------- PDF·HWP → 마크다운 ----------
    def convert_pdfs(self) -> None:
        """체크한 PDF·HWP(없으면 지금 보는 파일)를 원본 옆에 '이름.md'로 바꿔 쓰고 목록에 올린다."""
        if self._pdf2md is not None:
            self.statusBar().showMessage("마크다운으로 바꾸는 중입니다. 끝난 뒤 다시 하세요.", 4000)
            return
        checked = self._checked()
        srcs = [d.path for d in checked if d.kind in ("pdf", "hwp", "office")] or (
            [self.current.path] if self.current is not None and self.current.kind in ("pdf", "hwp", "office") else []
        )
        if not srcs:
            QMessageBox.information(
                self, "MD로 바꾸기", "바꿀 파일이 없습니다.\nPDF·HWP·워드·PPT·엑셀 파일을 목록에 올려 체크하거나, 그 파일을 연 채로 다시 누르세요."
            )
            return
        self._pdf2md_total, self._pdf2md_out, self._pdf2md_fail = len(srcs), [], []
        self.pdf2md_action.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        self.statusBar().showMessage(f"마크다운으로 바꾸는 중... (0/{len(srcs)})")
        jobs: list[tuple[Path, Path]] = []
        for src in srcs:  # 쓸 이름을 미리 정한다(같은 묶음끼리도 겹치지 않게, 그림 폴더 이름도 여기서 정해짐)
            jobs.append((src, pdf2md.md_path_for(src, {o for _p, o in jobs})))
        worker = PdfToMdWorker(jobs, self)
        worker.converted.connect(self._on_pdf_converted)
        worker.finished.connect(self._on_pdf2md_finished)
        self._pdf2md = worker
        worker.start()

    def _on_pdf_converted(self, pdf: Path, out: Path, result) -> None:
        if isinstance(result, Exception):
            self._pdf2md_fail.append(f"{pdf.name}: {result}")
        elif not result.strip():  # 글자를 하나도 못 뽑음(스캔본 등)
            self._pdf2md_fail.append(f"{pdf.name}: 뽑을 글자가 없습니다(스캔한 그림 PDF일 수 있음)")
        else:
            if out.exists():  # 바꾸는 사이 같은 이름이 생겼으면 덮어쓰지 않는다
                out = pdf2md.md_path_for(pdf, set(self._pdf2md_out))
            try:
                out.write_text(result, encoding="utf-8")
                self._pdf2md_out.append(out)
            except OSError as e:
                self._pdf2md_fail.append(f"{pdf.name}: {e}")
        done = len(self._pdf2md_out) + len(self._pdf2md_fail)
        self.statusBar().showMessage(f"마크다운으로 바꾸는 중... ({done}/{self._pdf2md_total})")

    def _on_pdf2md_finished(self) -> None:
        self._pdf2md.deleteLater()
        self._pdf2md = None
        QApplication.restoreOverrideCursor()
        self.pdf2md_action.setEnabled(True)
        if self._pdf2md_out:
            self.open_paths([str(p) for p in self._pdf2md_out])
            names = ", ".join(p.name for p in self._pdf2md_out[:3]) + (" ..." if len(self._pdf2md_out) > 3 else "")
            self.statusBar().showMessage(f"{len(self._pdf2md_out)}개를 마크다운으로 바꿨습니다: {names}", 8000)
            # 어디에 저장됐는지 경로를 보여 준다(원본 옆) — [폴더 열기]로 바로 확인
            paths = "\n".join(f"  • {p}" for p in self._pdf2md_out[:10]) + ("\n  ..." if len(self._pdf2md_out) > 10 else "")
            box = QMessageBox(self)
            box.setWindowTitle("MD로 바꾸기")
            box.setIcon(QMessageBox.Icon.Information)
            box.setText(
                f"{len(self._pdf2md_out)}개를 마크다운으로 바꿔 원본 옆에 저장했습니다.\n\n{paths}\n\n"
                "그림이 있으면 옆 '이름_images' 폴더에 함께 있습니다. 바뀐 파일은 목록에도 올렸습니다."
            )
            open_btn = box.addButton("폴더 열기", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("확인", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is open_btn:  # 탐색기에서 첫 파일을 골라 보여 준다
                subprocess.Popen(["explorer", "/select,", str(self._pdf2md_out[0])])
        else:
            self.statusBar().clearMessage()
        if self._pdf2md_fail:
            QMessageBox.warning(self, "MD로 바꾸기", "바꾸지 못한 파일이 있습니다.\n\n" + "\n".join(self._pdf2md_fail))

    # ---------- 인쇄·PDF ----------
    def _checked_docs(self, what: str) -> list[Doc]:
        """체크한 문서. 없으면 지금 보는 문서만 할지 묻는다."""
        checked = self._checked()
        if not checked and self.current is not None:
            r = QMessageBox.question(
                self, what, f"체크한 파일이 없습니다.\n지금 보고 있는 문서만 {what}할까요?"
            )
            checked = [self.current] if r == QMessageBox.StandardButton.Yes else []
        pdfs = [d for d in checked if d.is_pdf]
        if pdfs:  # PDF는 이미 인쇄용 문서라 여기서 다시 만들지 않는다
            names = "\n".join(f"  • {d.name}" for d in pdfs[:10]) + ("\n  ..." if len(pdfs) > 10 else "")
            QMessageBox.information(
                self, what, f"PDF 파일은 {what}에서 뺍니다(PDF 보기 프로그램에서 인쇄하세요).\n{names}"
            )
        return [d for d in checked if not d.is_pdf]

    def _load_offscreen(self, docs: list[Doc], on_loaded) -> QWebEngineView:
        """화면에 띄우지 않는 뷰에 인쇄용 HTML을 올리고, 다 읽으면 on_loaded(view, ok)."""
        view = QWebEngineView()
        self._print_jobs.append(view)
        html = print_document([(d.name, d.path.name if d.is_image else d.qdoc.toPlainText(), d.base_dir, d.kind) for d in docs])
        # setHtml은 2MB를 넘으면 조용히 실패하므로 임시 파일로 써서 읽힌다
        fd, tmp = tempfile.mkstemp(prefix="mdeditor-", suffix=".html")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(html)
        view.setProperty("tmpfile", tmp)
        def loaded(ok: bool) -> None:
            if not ok:
                on_loaded(view, False)
                return
            attempts = 0

            def wait_for_mermaid() -> None:
                nonlocal attempts
                attempts += 1

                def checked(ready) -> None:
                    if ready is True or attempts >= 200:  # 최대 10초 뒤에는 인쇄를 계속한다
                        on_loaded(view, True)
                    else:
                        QTimer.singleShot(50, wait_for_mermaid)

                view.page().runJavaScript("window.__mdMermaidReady !== false", checked)

            wait_for_mermaid()

        view.loadFinished.connect(loaded)
        view.load(QUrl.fromLocalFile(tmp))
        return view

    def _done_offscreen(self, view: QWebEngineView, msg: str | None = None) -> None:
        if view in self._print_jobs:
            self._print_jobs.remove(view)
        if tmp := view.property("tmpfile"):
            Path(tmp).unlink(missing_ok=True)
        view.deleteLater()
        if msg:
            self.statusBar().showMessage(msg, 8000)

    def save_pdf(self) -> None:
        docs = self._checked_docs("PDF로 저장")
        if not docs:
            return
        if len(docs) == 1:
            stem = docs[0].path.stem if docs[0].path else docs[0].name
            path, _ = QFileDialog.getSaveFileName(
                self, "PDF로 저장", str(Path(self._last_dir()) / f"{stem}.pdf"), "PDF (*.pdf)"
            )
            if not path:
                return
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
            self.export_pdfs([(docs[0], path)])
            return

        # 여러 개: 한 폴더에 모을지, 파일마다 그 파일이 있는 폴더에 둘지 먼저 묻는다(기능 요청 #9)
        box = QMessageBox(self)
        box.setWindowTitle("PDF로 저장")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"PDF {len(docs)}개를 어디에 저장할까요?")
        one = box.addButton("한 폴더에 모아 저장", QMessageBox.ButtonRole.AcceptRole)
        each = box.addButton("각 파일의 폴더에 저장", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is each:
            jobs = pdf_jobs_each(docs, Path(self._last_dir()))
        elif box.clickedButton() is one:
            folder = QFileDialog.getExistingDirectory(self, f"PDF {len(docs)}개를 저장할 폴더", self._last_dir())
            if not folder:
                return
            jobs = list(zip(docs, pdf_names(docs, Path(folder))))
        else:
            return
        exists = [p for _, p in jobs if Path(p).exists()]
        if exists:
            names = "\n".join(f"  • {Path(p).name}" for p in exists[:10]) + ("\n  ..." if len(exists) > 10 else "")
            r = QMessageBox.question(self, "PDF로 저장", f"같은 이름의 PDF가 이미 있습니다.\n{names}\n\n덮어쓸까요?")
            if r != QMessageBox.StandardButton.Yes:
                return
        self.export_pdfs(jobs)

    def save_images(self) -> None:
        """지금 보는 문서의 고른 쪽을 쪽마다 PNG로 저장한다(#25). PDF는 그대로, 다른 문서는 PDF로 만든 뒤 바꾼다."""
        d = self.current
        if d is None or d.is_image:
            QMessageBox.information(self, "쪽을 그림으로 저장", "문서나 PDF를 열고 해 주세요.")
            return
        if d.is_pdf:
            self._save_page_images(d, d.path)
            return
        fd, tmp = tempfile.mkstemp(prefix="mdeditor-", suffix=".pdf")
        os.close(fd)
        layout = QPageLayout(
            QPageSize(QPageSize.PageSizeId.A4),
            QPageLayout.Orientation.Portrait,
            QMarginsF(15, 15, 15, 15),
            QPageLayout.Unit.Millimeter,
        )
        self.statusBar().showMessage(f"쪽을 나누는 중... {d.name}")

        def loaded(view: QWebEngineView, ok: bool) -> None:
            def finished(_path: str, success: bool) -> None:
                self._done_offscreen(view)
                if success:
                    self._save_page_images(d, Path(tmp))
                else:
                    QMessageBox.warning(self, "쪽을 그림으로 저장", "쪽을 나누지 못했습니다.")
                Path(tmp).unlink(missing_ok=True)

            if not ok:
                self._done_offscreen(view, "쪽을 나누지 못했습니다.")
                Path(tmp).unlink(missing_ok=True)
                return
            view.page().pdfPrintingFinished.connect(finished)
            view.page().printToPdf(tmp, layout)

        self._load_offscreen([d], loaded)

    def _save_page_images(self, d: Doc, pdf: Path) -> None:
        title = "쪽을 그림으로 저장"
        count = pageimg.page_count(pdf)
        text, ok = QInputDialog.getText(self, title, f"그림으로 만들 쪽 (모두 {count}쪽)\n예: 1, 3-5 — 비우면 모든 쪽")
        if not ok:
            self.statusBar().clearMessage()
            return
        pages = pageimg.parse_pages(text, count)
        if pages is None:
            QMessageBox.warning(self, title, f"쪽 번호를 알아보지 못했습니다: {text}\n1부터 {count}까지, 예: 1, 3-5")
            return
        folder = d.path.parent if d.path else Path(self._last_dir())
        stem = _BAD_CHARS.sub("_", d.path.stem if d.path else d.name).strip() or "문서"
        outs = [folder / f"{stem}-{p}쪽.png" for p in pages]
        exists = [o for o in outs if o.exists()]
        if exists:
            names = "\n".join(f"  • {o.name}" for o in exists[:10]) + ("\n  ..." if len(exists) > 10 else "")
            if QMessageBox.question(self, title, f"같은 이름의 그림이 이미 있습니다.\n{names}\n\n덮어쓸까요?") != QMessageBox.StandardButton.Yes:
                return
        try:
            pageimg.save_pages(pdf, pages, outs)
        except Exception as e:
            QMessageBox.warning(self, title, f"그림을 저장하지 못했습니다.\n{e}")
            return
        self.statusBar().showMessage(f"그림 {len(outs)}장을 저장했습니다: {folder}", 10000)

    def export_pdfs(self, jobs: list[tuple[Doc, str]]) -> None:
        """문서마다 PDF 하나씩, 차례로 저장. 글자가 살아 있는 PDF라 검색·복사가 된다."""
        layout = QPageLayout(
            QPageSize(QPageSize.PageSizeId.A4),
            QPageLayout.Orientation.Portrait,
            QMarginsF(15, 15, 15, 15),
            QPageLayout.Unit.Millimeter,
        )
        total, failed = len(jobs), []
        queue = list(jobs)
        self.settings.setValue("lastDir", str(Path(jobs[0][1]).parent))

        def next_job() -> None:
            if not queue:
                done = total - len(failed)
                folders = {str(Path(p).parent) for _, p in jobs}
                where = jobs[0][1] if total == 1 else (folders.pop() if len(folders) == 1 else "각 파일의 폴더")
                self.statusBar().showMessage(f"PDF {done}/{total}개를 저장했습니다: {where}", 10000)
                if failed:
                    QMessageBox.warning(
                        self,
                        "PDF 저장 실패",
                        "다음 파일을 저장하지 못했습니다.\n"
                        + "\n".join(f"  • {p}" for p in failed)
                        + "\n\n같은 PDF가 다른 프로그램에서 열려 있지 않은지 확인하세요.",
                    )
                return
            doc, path = queue.pop(0)
            self.statusBar().showMessage(f"PDF로 저장하는 중... ({total - len(queue)}/{total}) {doc.name}")

            def loaded(view: QWebEngineView, ok: bool) -> None:
                if not ok:
                    failed.append(path)
                    self._done_offscreen(view)
                    next_job()
                    return

                def finished(file_path: str, success: bool) -> None:
                    if not success:
                        failed.append(file_path)
                    self._done_offscreen(view)
                    next_job()

                view.page().pdfPrintingFinished.connect(finished)
                view.page().printToPdf(path, layout)

            self._load_offscreen([doc], loaded)

        next_job()

    def print_checked(self) -> None:
        checked = self._checked_docs("인쇄")
        if not checked:
            return

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPageMargins(QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter)
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle(f"인쇄 — {len(checked)}개 파일")
        if dialog.exec() != QPrintDialog.DialogCode.Accepted:
            return
        self.print_docs(checked, printer)

    def print_docs(self, checked: list[Doc], printer: QPrinter) -> None:
        self._printer = printer  # 인쇄가 끝날 때까지 살려 둔다
        self.statusBar().showMessage(f"{len(checked)}개 파일을 인쇄하는 중...")

        def loaded(view: QWebEngineView, ok: bool) -> None:
            if not ok:
                self._done_offscreen(view, "인쇄에 실패했습니다.")
                return
            view.printFinished.connect(
                lambda success: self._done_offscreen(
                    view, f"{len(checked)}개 파일을 인쇄했습니다." if success else "인쇄에 실패했습니다."
                )
            )
            view.print(printer)

        self._load_offscreen(checked, loaded)

    # ---------- 설정 ----------
    def _last_dir(self) -> str:
        return str(self.settings.value("lastDir", str(Path.home() / "Documents")))

    def _restore(self) -> None:
        if g := self.settings.value("geometry"):
            self.restoreGeometry(g)
        else:
            self.resize(1400, 850)
        if s := self.settings.value("splitter"):
            self.splitter.restoreState(s)

    # ---------- 버전·변경 이력 ----------
    def show_changelog(self, text: str | None = None, title: str = "새 기능·변경 이력") -> None:
        """변경 이력을 뷰어와 같은 모양으로 보여 준다(최근 두 버전까지). text를 주면 그 부분만."""
        text = changelog.latest(changelog.read_changelog(), __version__) if text is None else text
        if not text.strip():
            QMessageBox.information(self, title, f"mdEditor v{__version__}\n변경 이력 파일을 찾지 못했습니다.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"{title} — mdEditor v{__version__}")
        dlg.resize(780, 640)
        box = QVBoxLayout(dlg)
        view = QWebEngineView(dlg)
        view.setPage(PreviewPage(view))  # 이력 속 링크는 기본 브라우저로
        view.setHtml(page(render_any(text, None, "md"), title=title), QUrl("about:blank"))
        box.addWidget(view)
        buttons = QDialogButtonBox()
        buttons.addButton("닫기", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(dlg.reject)
        box.addWidget(buttons)
        dlg.exec()

    def show_whats_new(self) -> None:
        """새 버전으로 처음 켰을 때 한 번: 지난번에 쓰던 버전 다음부터 바뀐 내용."""
        last = self.settings.value("lastSeenVersion", None)
        if last == __version__:
            return
        self.settings.setValue("lastSeenVersion", __version__)
        text = changelog.changes_since(changelog.read_changelog(), last, __version__)
        if text:
            self.show_changelog(text, "새 버전에서 바뀐 내용")

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "mdEditor 정보",
            f"<h3>mdEditor v{__version__}</h3>"
            "<p>Windows용 마크다운 편집기 — [파일 목록 | 원본 | 뷰어]</p>"
            "<p><a href='https://github.com/KimJin777/markDown'>github.com/KimJin777/markDown</a></p>"
            "<p>업데이트: <code>uv tool upgrade --python 3.13 markdown-editor</code></p>"
            "<p>라이선스: GNU AGPL v3.0 이상</p>",
        )

    # ---------- 바탕화면 바로가기 ----------
    def make_shortcut(self, first_run: bool = False) -> None:
        """처음 실행할 때 한 번 자동으로, 또는 메뉴에서 직접 바탕화면에 mdEditor 바로가기를 만든다."""
        if first_run and self.settings.value("shortcutDone", False, type=bool):
            return
        target = shortcut.launcher_path()
        if target is None:  # 개발용 실행(.venv)이면 만들지 않는다
            if not first_run:
                QMessageBox.information(self, "바로가기", "개발용 실행에서는 바로가기를 만들지 않습니다.\n설치한 mdEditor(또는 실행 파일)로 실행해 주세요.")
            return
        desktop = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation))
        if first_run and (desktop / shortcut.SHORTCUT_NAME).exists():
            self.settings.setValue("shortcutDone", True)
            return
        try:
            lnk = shortcut.create(desktop, target, ICON if ICON.exists() else None)
        except Exception as e:  # noqa: BLE001 — 바로가기 실패로 프로그램이 멈추면 안 된다
            self.settings.setValue("shortcutDone", True)  # 매번 다시 시도하지 않는다(메뉴로 다시 만들 수 있음)
            self.statusBar().showMessage(f"바탕화면 바로가기를 만들지 못했습니다: {e}", 8000)
            return
        self.settings.setValue("shortcutDone", True)
        self.statusBar().showMessage(f"바탕화면에 바로가기를 만들었습니다: {lnk}", 8000)

    # ---------- .md 파일 연결·한 번만 실행 ----------
    def register_file_assoc(self) -> None:
        """mdEditor를 .md 파일의 '연결 프로그램'에 올리고, Windows의 '항상 이 앱으로 열기' 고르는 창을 띄운다."""
        title = ".md 파일 연결"
        exe = shortcut.launcher_path()
        if exe is None:
            QMessageBox.information(self, title, "개발용 실행에서는 등록하지 않습니다.\n설치한 mdEditor(또는 실행 파일)로 실행해 주세요.")
            return
        try:
            fileassoc.register(exe, ICON if ICON.exists() else None)
        except OSError as e:
            QMessageBox.warning(self, title, f"등록하지 못했습니다.\n{e}")
            return
        if sys.getwindowsversion().build >= 22000:  # Windows 11: 고르기 창에 '항상'이 없어 설정에서 고른다
            steps = (
                "[지금 고르기]를 누르면 Windows 설정의 mdEditor 기본 앱 페이지가 열립니다.\n"
                ".md를 누르고 mdEditor를 고른 뒤 [기본값 설정]을 누르세요(.markdown·.mdown도 같게 할 수 있음)."
            )
        else:
            steps = "[지금 고르기]를 누르면 나오는 창에서 mdEditor를 고르고 '항상'을 누르세요."
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(
            "mdEditor를 .md 파일의 '연결 프로그램'에 올렸습니다.\n\n"
            f"마지막으로 한 번만 고르면 됩니다(Windows가 프로그램이 직접 바꾸는 것을 막아 둠).\n{steps}"
        )
        pick = box.addButton("지금 고르기", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("나중에", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is pick:
            self._pick_default_app()

    def _pick_default_app(self) -> None:
        """기본 앱 고르기. Windows 11은 프로그램이 띄우는 고르기 창에 '항상'이 없어(기본 앱 직접 변경 차단)
        설정의 mdEditor 기본 앱 페이지를 연다. 그 전 Windows는 '어떻게 여시겠어요?' 창을 띄운다."""
        if sys.getwindowsversion().build >= 22000:  # Windows 11 (등록은 register()의 Capabilities가 해 둠)
            QDesktopServices.openUrl(QUrl("ms-settings:defaultapps?registeredAppUser=mdEditor"))
            return
        d = self.current
        if d is not None and d.path and d.path.suffix.lower() == ".md" and d.path.exists():
            sample = d.path
        else:
            sample = Path(tempfile.gettempdir()) / "mdEditor 연결 고르기.md"
            sample.write_text("# mdEditor\n", encoding="utf-8")
        if not fileassoc.open_with_dialog(sample, int(self.winId())):
            QDesktopServices.openUrl(QUrl("ms-settings:defaultapps"))  # 설정 → 앱 → 기본 앱

    def register_folder_menu(self) -> None:
        """탐색기에서 폴더를 오른쪽 클릭하면 'mdEditor로 열기'가 나오게 등록한다(지금 사용자의 레지스트리만)."""
        title = "폴더 오른쪽 클릭 메뉴"
        exe = shortcut.launcher_path()
        if exe is None:
            QMessageBox.information(self, title, "개발용 실행에서는 등록하지 않습니다.\n설치한 mdEditor(또는 실행 파일)로 실행해 주세요.")
            return
        try:
            fileassoc.register_folder_menu(exe, ICON if ICON.exists() else None)
        except OSError as e:
            QMessageBox.warning(self, title, f"등록하지 못했습니다.\n{e}")
            return
        QMessageBox.information(
            self,
            title,
            "탐색기에서 폴더를 오른쪽 클릭하면 'mdEditor로 열기'가 나옵니다.\n"
            "누르면 그 폴더가 하위 폴더까지 파일 목록에 트리로 올라갑니다(켜져 있으면 그 창에).\n\n"
            "Windows 11의 간단한 메뉴에는 안 보일 수 있습니다 — '더 많은 옵션 표시'(또는 Shift+오른쪽 클릭)를 누르면 보입니다.",
        )

    def unregister_folder_menu(self) -> None:
        try:
            fileassoc.unregister_folder_menu()
        except OSError as e:
            QMessageBox.warning(self, "폴더 오른쪽 클릭 메뉴", f"빼지 못했습니다.\n{e}")
            return
        QMessageBox.information(self, "폴더 오른쪽 클릭 메뉴", "폴더 오른쪽 클릭 메뉴에서 'mdEditor로 열기'를 뺐습니다.")

    def unregister_file_assoc(self) -> None:
        try:
            fileassoc.unregister((shortcut.launcher_path() or Path("mdEditor.exe")).name)
        except OSError as e:
            QMessageBox.warning(self, ".md 파일 연결", f"해제하지 못했습니다.\n{e}")
            return
        QMessageBox.information(
            self,
            ".md 파일 연결",
            "mdEditor를 .md 파일의 '연결 프로그램'에서 뺐습니다.\n"
            "기본 앱으로 골라 두었다면 Windows 설정 → 앱 → 기본 앱에서 다른 프로그램을 고르세요.",
        )

    def check_update(self) -> None:
        """도움말 → 업데이트 확인: 새 버전이 있으면 바뀐 내용을 보여 주고, 원하면 닫은 뒤 업데이트하고 다시 켠다."""
        title = "업데이트 확인"
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            latest, notes = update.check(__version__)
        except OSError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, title, f"새 버전을 확인하지 못했습니다(인터넷 연결을 확인하세요).\n\n{e}")
            return
        QApplication.restoreOverrideCursor()
        if not update.is_newer(latest, __version__):
            QMessageBox.information(self, title, f"지금 최신 버전입니다 (v{__version__}).")
            return
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"<b>새 버전 v{latest}이 있습니다.</b> (지금 v{__version__})")
        box.setTextFormat(Qt.TextFormat.RichText)
        notes = re.sub(r"^## (.+)$", r"**\1**", notes, flags=re.M)  # 상자 안에서는 버전 제목을 작게
        notes_html = render_any(notes, None, "md") if notes else ""  # 바뀐 내용(최근 두 버전까지)
        kind, uv = update.install_kind(), update.find_uv()
        if kind == "uv" and uv is not None:
            box.setInformativeText(
                notes_html + "<p>[지금 업데이트]를 누르면 mdEditor를 닫고 새 버전을 받은 뒤 다시 켭니다"
                "(명령 창이 잠깐 뜹니다).<br>저장하지 않은 문서가 있으면 먼저 묻습니다.</p>"
            )
            go = box.addButton("지금 업데이트", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("나중에", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is go and self.close():  # 닫기를 취소하면(저장 묻기에서 취소) 업데이트도 안 함
                update.start_updater(uv, shortcut.launcher_path())
            return
        how = {
            "exe": f"실행 파일 배포본은 저장소에서 새로 받아 주세요:<br>https://github.com/{update.REPO}",
            "dev": "개발용 실행입니다. 저장소에서 git pull 하세요.",
        }.get(kind, f"mdEditor를 닫고 PowerShell에서 실행하세요:<br><code>uv tool upgrade --python {update.PYTHON} {update.PACKAGE}</code>")
        box.setInformativeText(notes_html + f"<p>{how}</p>")
        box.addButton("닫기", QMessageBox.ButtonRole.RejectRole)
        box.exec()

    def request_feature(self) -> None:
        """도움말 → 기능 추가 요청: 저장소의 GitHub 이슈 쓰기 화면을 연다(따로 DB 없이 요청이 한곳에 모임)."""
        r = QMessageBox.information(
            self,
            "기능 추가 요청",
            "웹 브라우저에서 mdEditor 저장소(GitHub)의 '새 이슈' 쓰기 화면을 엽니다.\n"
            "제목과 내용을 적고 [Submit new issue]를 누르면 요청이 접수됩니다.\n"
            "(GitHub 계정으로 로그인해야 합니다. 버전 정보는 미리 채워 둡니다.)",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
        )
        if r == QMessageBox.StandardButton.Ok:
            QDesktopServices.openUrl(QUrl(feature_request_url(__version__)))

    def receive_paths(self, paths: list[str]) -> None:
        """다른 곳에서 mdEditor를 또 실행함(.md 더블클릭 등): 새 창 대신 이 창에 올리고 앞으로 나온다."""
        if paths:
            self.open_paths(paths)
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("mdEditor")
    app.setApplicationVersion(__version__)
    if sys.platform == "win32":  # 작업 표시줄에 파이썬 아이콘 대신 mdEditor 아이콘이 보이게
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KimJin777.mdEditor")
        except (AttributeError, OSError):
            pass
    app.setWindowIcon(QIcon(str(ICON)))
    paths = [str(Path(a).resolve()) for a in sys.argv[1:]]  # .md 더블클릭·실행 파일에 끌어다 놓기
    if single.send_to_running(paths):  # 이미 켜져 있으면 그 창에 넘기고 끝낸다
        sys.exit(0)
    win = MainWindow()
    win.show()
    win._single = single.listen(win.receive_paths, parent=win)  # 다음에 실행되는 mdEditor가 넘기는 파일을 받는다
    if paths:
        win.open_paths(paths)
    QTimer.singleShot(800, win.offer_recovery)  # 지난 실행이 갑자기 꺼졌으면 저장 안 했던 내용 복구를 묻는다
    QTimer.singleShot(1500, lambda: win.make_shortcut(first_run=True))  # 창이 뜬 뒤에
    QTimer.singleShot(2500, win.show_whats_new)  # 새 버전으로 처음 켰으면 바뀐 내용을 보여 준다
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
