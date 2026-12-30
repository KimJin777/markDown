'use strict';
const $ = id => document.getElementById(id);
const app = $('app'), ta = $('text'), view = $('view'), nameBox = $('name');
const wide = matchMedia('(min-width: 760px)');

/* ---------- 보기: 마크다운 → 거른 화면 ---------- */
const md = markdownit({ html: true });

// 표준 규칙은 **"인용"**은 처럼 문장 부호 뒤에 한글이 붙으면 굵게로 보지 않는다. 한글이 붙은 자리는 풀어 준다.
const scan = md.inline.State.prototype.scanDelims;
md.inline.State.prototype.scanDelims = function (start, canSplitWord) {
  const r = scan.call(this, start, canSplitWord);
  const before = this.src[start - 1] || ' ', after = this.src[start + r.length] || ' ';
  if (canSplitWord && /[가-힣]/.test(before + after)) {
    if (!/\s/.test(after)) r.can_open = true;
    if (!/\s/.test(before)) r.can_close = true;
  }
  return r;
};

const CLEAN = {
  ALLOWED_TAGS: ['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'br', 'hr', 'div', 'span', 'a', 'img', 'ul', 'ol', 'li', 'blockquote', 'pre', 'code',
    'table', 'thead', 'tbody', 'tr', 'th', 'td', 'strong', 'em', 'b', 'i', 'u', 's', 'del', 'ins', 'mark', 'sub', 'sup', 'kbd', 'small',
    'details', 'summary'],
  ALLOWED_ATTR: ['href', 'src', 'alt', 'title', 'align', 'colspan', 'rowspan', 'start', 'open', 'style'],
  ALLOW_DATA_ATTR: false,
  ALLOW_ARIA_ATTR: false,
  RETURN_DOM: true, // 화면과 떨어진 문서라 다 고쳐서 옮길 때까지 그림 등을 불러오지 않는다
};
// 모양 지정은 표의 정렬과 윈도우용 mdEditor가 쓰는 글자색·크기·쪽 나눔만 받는다.
const STYLE = /^\s*(color|font-size|text-align|page-break-after)\s*:\s*(#[0-9a-f]{6}|\d{1,2}px|left|center|right|always)\s*;?\s*$/i;

function render() {
  const out = DOMPurify.sanitize(md.render(ta.value), CLEAN);
  for (const el of out.querySelectorAll('[style]')) {
    const m = STYLE.exec(el.getAttribute('style'));
    el.removeAttribute('style');
    if (m) el.style.setProperty(m[1], m[2]);
  }
  for (const a of out.querySelectorAll('a')) {
    if (/^(https?:|mailto:|tel:)/i.test(a.getAttribute('href') || '')) {
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
    } else a.removeAttribute('href');
  }
  // 바깥 그림은 저절로 불러오지 않고, 눌러서 여는 링크로 바꾼다.
  for (const img of out.querySelectorAll('img')) {
    const src = img.getAttribute('src') || '';
    if (/^data:image\//i.test(src)) continue;
    const web = /^https?:/i.test(src) && !img.closest('a');
    const el = document.createElement(web ? 'a' : 'span');
    if (web) Object.assign(el, { href: src, target: '_blank', rel: 'noopener noreferrer' });
    el.textContent = `[그림: ${img.alt || src}]`;
    img.replaceWith(el);
  }
  for (const li of out.querySelectorAll('li')) {
    const at = li.firstElementChild?.tagName === 'P' && !li.firstChild.data?.trim() ? li.firstElementChild : li;
    const m = /^\[([ xX])\]\s/.exec(at.firstChild?.data || '');
    if (!m) continue;
    at.firstChild.data = at.firstChild.data.slice(m[0].length);
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.disabled = true;
    if (m[1] !== ' ') box.setAttribute('checked', '');
    at.prepend(box);
    li.classList.add('task');
  }
  view.replaceChildren(...out.childNodes);
}

let renderTimer;
function renderSoon() {
  clearTimeout(renderTimer);
  if (wide.matches) renderTimer = setTimeout(render, 150);
}

let writeScroll = 0;
function setMode(viewing) {
  if (viewing === app.classList.contains('viewing')) return;
  if (viewing) {
    writeScroll = ta.scrollTop;
    ta.blur();
    render();
  }
  app.classList.toggle('viewing', viewing);
  $('writeBtn').setAttribute('aria-pressed', !viewing);
  $('viewBtn').setAttribute('aria-pressed', viewing);
  if (!viewing) ta.scrollTop = writeScroll;
}
$('writeBtn').onclick = () => setMode(false);
$('viewBtn').onclick = () => setMode(true);
wide.onchange = render;

/* ---------- 되돌리기·다시 하기 ---------- */
// 자판 입력과 서식 단추를 한 이력으로 다룬다. 바뀐 부분만 기억하고, 이어서 친 글자는 한 묶음으로 본다.
let undos, redos, now, base, lastAt, composing = false, composed = false, selBefore = [0, 0];

function resetHistory() {
  undos = [];
  redos = [];
  now = ta.value;
  lastAt = 0;
  historyButtons();
}
function historyButtons() {
  document.querySelector('[data-do=undo]').disabled = !undos.length;
  document.querySelector('[data-do=redo]').disabled = !redos.length;
}
function diff(a, b) {
  const max = Math.min(a.length, b.length);
  let s = 0, e = 0;
  while (s < max && a[s] === b[s]) s++;
  while (e < max - s && a[a.length - 1 - e] === b[b.length - 1 - e]) e++;
  return { at: s, del: a.slice(s, a.length - e), ins: b.slice(s, b.length - e) };
}
function record(alone) {
  const text = ta.value;
  if (text === now) return;
  // 커서를 옮기지 않고 이어서 친 것만 묶는다.
  const join = !alone && lastAt && (composed || (Date.now() - lastAt < 800 && selBefore[1] === undos.at(-1).after[1]));
  const before = join ? undos.pop().before : selBefore;
  if (!join) base = now;
  undos.push({ ...diff(base, text), before, after: [ta.selectionStart, ta.selectionEnd] });
  if (undos.length > 500) undos.shift();
  redos = [];
  now = text;
  composed = composing;
  lastAt = alone ? 0 : Date.now();
  historyButtons();
}
function setText(text, from, to) { // 보던 자리를 지키며 글을 바꾼다
  const top = ta.scrollTop;
  ta.value = text;
  ta.setSelectionRange(from, to);
  ta.scrollTop = top;
}
function step(from, to, out, back, sel) {
  const d = from.pop();
  if (!d) return;
  to.push(d);
  now = now.slice(0, d.at) + d[back] + now.slice(d.at + d[out].length);
  setText(now, ...d[sel]);
  lastAt = 0;
  historyButtons();
  changed();
  showCaret();
}
const undo = () => step(undos, redos, 'ins', 'del', 'before');
const redo = () => step(redos, undos, 'del', 'ins', 'after');

ta.addEventListener('beforeinput', e => {
  if (e.inputType === 'historyUndo') { e.preventDefault(); undo(); }
  else if (e.inputType === 'historyRedo') { e.preventDefault(); redo(); }
  else if (!composed) selBefore = [ta.selectionStart, ta.selectionEnd];
});
ta.addEventListener('compositionstart', () => { composing = true; composed = false; });
ta.addEventListener('compositionend', () => { composing = composed = false; });
ta.addEventListener('input', () => { record(); changed(); });
ta.addEventListener('keydown', e => {
  if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
  const k = e.key.toLowerCase();
  if (k === 'z' || k === 'y') { e.preventDefault(); k === 'y' || e.shiftKey ? redo() : undo(); }
});

/* ---------- 서식 단추 ---------- */
// 글의 a~b를 s로 바꾸고 from~to를 고른 상태로 둔다.
function edit(a, b, s, from, to = from) {
  selBefore = [ta.selectionStart, ta.selectionEnd];
  setText(ta.value.slice(0, a) + s + ta.value.slice(b), from, to);
  record(true);
  changed();
  showCaret();
}

function mark(n) { // n: 굵게 2, 기울임 1
  const t = ta.value, m = '*'.repeat(n);
  let a = ta.selectionStart, b = ta.selectionEnd;
  while (a < b && /\s/.test(t[a])) a++;
  while (b > a && /\s/.test(t[b - 1])) b--;
  // 고른 부분에 별표까지 들어 있으면 별표 안쪽을 고른 것으로 본다.
  while (b - a > 2 && t[a] === '*' && t[b - 1] === '*') { a++; b--; }
  let left = 0, right = 0;
  while (t[a - 1 - left] === '*') left++;
  while (t[b + right] === '*') right++;
  const both = Math.min(left, right);
  if (n === 2 ? both >= 2 : both % 2) return edit(a - n, b + n, t.slice(a, b), a - n, b - n);
  if (a === b) {
    // 굵은 글씨 끝에서 다시 누르면 별표 밖으로 나간다.
    const lineBefore = t.slice(t.lastIndexOf('\n', a - 1) + 1, a);
    if (!left && right >= n && lineBefore.split(m).length % 2 === 0) return ta.setSelectionRange(a + n, a + n);
  }
  edit(a, b, m + t.slice(a, b) + m, a + n, b + n);
}

function lines(change) { // 고른 줄 전체를 바꾼다
  const t = ta.value, s = ta.selectionStart, e = ta.selectionEnd;
  const a = s ? t.lastIndexOf('\n', s - 1) + 1 : 0;
  let b = t.indexOf('\n', e > s && t[e - 1] === '\n' ? e - 1 : e);
  if (b < 0) b = t.length;
  const old = t.slice(a, b), out = change(old.split('\n')).join('\n');
  if (s === e) {
    const at = Math.max(a, s + out.length - old.length);
    edit(a, b, out, at);
  } else edit(a, b, out, a, a + out.length);
}
function heading() {
  lines(ls => {
    const n = /^(#{1,6}) /.exec(ls[0])?.[1].length || 0;
    const head = n < 3 ? '#'.repeat(n + 1) + ' ' : '';
    return ls.map(l => l || ls.length === 1 ? head + l.replace(/^#{1,6} /, '') : l);
  });
}
const ITEM = /^(\s*)(?:[-*+] (\[[ xX]\] )?)?/;
function items(box) {
  lines(ls => {
    const used = ls.filter(l => l.trim() || ls.length === 1);
    const has = l => /^\s*[-*+] /.test(l) && !!ITEM.exec(l)[2] === box;
    const put = used.every(has) ? '' : box ? '- [ ] ' : '- ';
    return ls.map(l => !used.includes(l) || (put && has(l)) ? l : l.replace(ITEM, '$1' + put));
  });
}
function link() {
  const a = ta.selectionStart, b = ta.selectionEnd, s = ta.value.slice(a, b);
  if (/^https?:\/\/\S+$/.test(s)) return edit(a, b, `[](${s})`, a + 1);
  if (s) return edit(a, b, `[${s}](https://)`, a + s.length + 3, a + s.length + 11);
  edit(a, b, '[글자](https://)', a + 1, a + 3);
}
function table() {
  const t = ta.value;
  let at = t.indexOf('\n', ta.selectionEnd);
  if (at < 0) at = t.length;
  const line = t.slice(t.lastIndexOf('\n', at - 1) + 1, at);
  const prev = t.slice(0, at);
  const pre = !prev.trim() || (!line.trim() && /\n\s*\n$/.test(prev)) ? '' : line.trim() ? '\n\n' : '\n';
  const post = t.slice(at).startsWith('\n\n') ? '' : '\n';
  edit(at, at, pre + '| 제목 1 | 제목 2 |\n| --- | --- |\n| 내용 | 내용 |\n| 내용 | 내용 |' + post, at + pre.length + 2, at + pre.length + 6);
}

const actions = { heading, bold: () => mark(2), italic: () => mark(1), list: () => items(false), check: () => items(true), link, table, undo, redo };
// 단추가 초점을 가져가면 자판이 닫히므로 막는다.
for (const type of ['pointerdown', 'mousedown']) $('tools').addEventListener(type, e => e.preventDefault());
$('tools').addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b || ta.readOnly) return;
  ta.focus({ preventScroll: true });
  actions[b.dataset.do]();
});

/* ---------- 자판이 올라온 화면 맞추기 ---------- */
// 커서 줄이 가려져 있으면 보이는 곳으로 옮긴다. 같은 모양의 숨은 상자로 커서 높이를 잰다.
function showCaret() {
  const css = getComputedStyle(ta), box = document.createElement('div'), dot = document.createElement('span');
  for (const p of ['fontFamily', 'fontSize', 'lineHeight', 'letterSpacing', 'padding']) box.style[p] = css[p];
  Object.assign(box.style, { position: 'absolute', visibility: 'hidden', width: ta.clientWidth + 'px', whiteSpace: 'pre-wrap', overflowWrap: 'break-word' });
  dot.textContent = '|';
  box.append(ta.value.slice(0, ta.selectionEnd), dot);
  app.append(box);
  const top = dot.offsetTop, bottom = top + 34;
  box.remove();
  if (top < ta.scrollTop) ta.scrollTop = top - 16;
  else if (bottom > ta.scrollTop + ta.clientHeight) ta.scrollTop = bottom - ta.clientHeight + 16;
}
const vv = window.visualViewport;
let lastHeight = vv.height, fullHeight = vv.height, lastWidth = vv.width;
function fit() {
  if (vv.scale > 1.01) return; // 손가락으로 확대한 동안은 그대로 둔다
  if (vv.width !== lastWidth) fullHeight = 0; // 화면을 돌림
  lastWidth = vv.width;
  fullHeight = Math.max(fullHeight, vv.height);
  app.style.setProperty('--h', vv.height + 'px');
  app.style.setProperty('--top', vv.offsetTop + 'px');
  app.classList.toggle('keys', vv.height < fullHeight - 120);
  if (vv.height < lastHeight && document.activeElement === ta) showCaret();
  lastHeight = vv.height;
}
vv.addEventListener('resize', fit);
vv.addEventListener('scroll', fit);
fit();

/* ---------- 휴대폰 안에 보관 ---------- */
const LAST = 'mdeditor-mobile-last', DRAFT = 'mdeditor-mobile-draft';
let db, doc, dirty = false, kept = true, keepTimer;

const openDb = () => new Promise((ok, no) => {
  const r = indexedDB.open('mdeditor-mobile', 1);
  r.onupgradeneeded = () => r.result.createObjectStore('docs', { keyPath: 'id' });
  r.onsuccess = () => ok(r.result);
  r.onerror = () => no(r.error);
});
const store = (mode, run) => new Promise((ok, no) => {
  const t = db.transaction('docs', mode), r = run(t.objectStore('docs'));
  t.oncomplete = () => ok(r.result);
  t.onabort = () => no(t.error);
});

function status(text, bad) {
  $('status').textContent = text;
  $('status').classList.toggle('bad', !!bad);
}
function changed() {
  dirty = true;
  kept = false;
  status('보관 중…');
  clearTimeout(keepTimer);
  keepTimer = setTimeout(keep, 300);
  renderSoon();
}
const stamp = () => Object.assign(doc, { name: nameBox.value.trim(), text: ta.value, updated: Date.now() });
async function keep() {
  clearTimeout(keepTimer);
  if (!dirty) return;
  dirty = false;
  stamp();
  document.title = fileBase(doc);
  try {
    await store('readwrite', s => s.put({ ...doc }));
    localStorage.setItem(LAST, doc.id);
    if (!dirty) {
      kept = true;
      localStorage.removeItem(DRAFT);
      status('자동 보관됨');
    }
  } catch {
    dirty = true;
    status('보관 못 함 · 파일로 저장하세요', true);
  }
}
// 화면이 닫히는 순간에는 보관이 끝나기 전에 꺼질 수 있어, 바로 적히는 곳에도 남겨 다음에 열 때 살린다.
function leave() {
  if (kept || !db) return;
  try { localStorage.setItem(DRAFT, JSON.stringify(stamp())); } catch { /* 글이 너무 크면 keep만 믿는다 */ }
  keep();
}
document.addEventListener('visibilitychange', async () => {
  if (document.hidden) return leave();
  if (dirty || !db || !doc) return;
  // 다른 창에서 같은 글을 고쳤으면 새것으로 바꾼다.
  const saved = await store('readonly', s => s.get(doc.id));
  if (saved && saved.updated > doc.updated && !dirty) show(saved);
});
addEventListener('pagehide', leave);

const blank = () => ({ id: `${Date.now()}-${Math.random()}`, name: '', ext: '.md', text: '', updated: 0 });
function show(d) {
  doc = d;
  nameBox.value = d.name;
  ta.value = d.text;
  ta.setSelectionRange(0, 0);
  ta.scrollTop = writeScroll = view.scrollTop = 0;
  document.title = fileBase(d);
  status(d.updated ? '자동 보관됨' : '');
  if (db && d.updated) localStorage.setItem(LAST, d.id);
  resetHistory();
  render();
}
nameBox.addEventListener('input', changed);
nameBox.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing) nameBox.blur(); });

/* ---------- 문서 목록·새 글·열기 ---------- */
function fileBase(d) {
  const first = d.text.split('\n').find(l => l.trim()) || '';
  return (d.name || first.replace(/^[\s#>*+-]+|[*_`]/g, '').slice(0, 40)).replace(/[\\/:*?"<>|\x00-\x1f]/g, ' ').trim() || '새 글';
}
const when = new Intl.DateTimeFormat('ko', { month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit' });

async function fillList() {
  const docs = db ? (await store('readonly', s => s.getAll())).sort((a, b) => b.updated - a.updated) : [];
  $('list').replaceChildren(...docs.map(d => {
    const li = document.createElement('li'), open = document.createElement('button'), del = document.createElement('button');
    const title = document.createElement('span'), date = document.createElement('span');
    title.textContent = fileBase(d);
    date.textContent = when.format(d.updated);
    open.type = del.type = 'button';
    open.className = d.id === doc.id ? 'open now' : 'open';
    open.append(title, date);
    open.onclick = () => { if (d.id !== doc.id) show(d); $('docs').close(); };
    del.className = 'del';
    del.textContent = '지우기';
    del.setAttribute('aria-label', `${fileBase(d)} 지우기`);
    del.onclick = async () => {
      if (!confirm(`'${fileBase(d)}'을(를) 이 기기에서 지울까요?\n되돌릴 수 없습니다.`)) return;
      await store('readwrite', s => s.delete(d.id));
      if (d.id === doc.id) show(blank());
      fillList();
    };
    li.append(open, del);
    return li;
  }));
  if (!docs.length) {
    const li = document.createElement('li');
    li.className = 'none';
    li.textContent = '아직 없습니다';
    $('list').append(li);
  }
}
// 보관하지 못한 글이 있으면 다른 글로 넘어가기 전에 묻는다.
const mayLeave = async () => {
  await keep();
  return !dirty || confirm('지금 글을 보관하지 못했습니다. 넘어가면 사라집니다. 넘어갈까요?');
};
$('docsBtn').onclick = async () => {
  if (!doc || !await mayLeave()) return;
  await fillList();
  $('docs').showModal();
};
$('newBtn').onclick = () => {
  show(blank());
  setMode(false);
  $('docs').close();
  ta.focus();
};
$('openBtn').onclick = () => $('file').click();
$('file').onchange = async e => {
  const f = e.target.files[0];
  e.target.value = '';
  if (!f) return;
  const [, name, ext] = /^(.*?)(\.[^.]*)?$/s.exec(f.name);
  const text = /^\.(md|markdown|txt)$/i.test(ext || '.md') ? decode(await f.arrayBuffer()) : null;
  if (text === null) return alert('.md 또는 .txt 글 파일만 열 수 있습니다.');
  const docs = db ? await store('readonly', s => s.getAll()) : [];
  show(docs.find(d => d.name === name && d.text === text) || { ...blank(), name, text, ext: ext || '.md' });
  $('docs').close();
  changed();
  keep();
};
function decode(buf) {
  const b = new Uint8Array(buf);
  const kinds = b[0] === 0xff && b[1] === 0xfe ? ['utf-16le'] : b[0] === 0xfe && b[1] === 0xff ? ['utf-16be'] : ['utf-8', 'euc-kr'];
  for (const k of kinds) {
    try {
      const t = new TextDecoder(k, { fatal: true }).decode(b);
      if (!t.includes('\0')) return t.replace(/\r\n?/g, '\n');
    } catch { /* 다음 글자 방식으로 */ }
  }
  return null;
}

/* ---------- 저장·공유·PDF ---------- */
const current = () => ({ ...doc, name: nameBox.value.trim(), text: ta.value });
// 크롬 계열은 .md 공유를 막아 .txt로 보낸다(내용은 같다).
const shareExt = /Chrome\//.test(navigator.userAgent) ? '.txt' : '.md';
const shareFile = d => new File([d.text], fileBase(d) + shareExt, { type: shareExt === '.txt' ? 'text/plain' : 'text/markdown' });

$('shareBtn').hidden = !navigator.canShare?.({ files: [shareFile({ name: '글', text: '글' })] });
$('saveBtn').onclick = () => { if (doc) { keep(); $('save').showModal(); } };
$('downBtn').onclick = () => {
  const d = current(), a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([d.text], { type: 'text/markdown' }));
  a.download = fileBase(d) + d.ext;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  $('save').close();
};
$('shareBtn').onclick = async () => {
  $('save').close();
  try {
    await navigator.share({ files: [shareFile(current())] });
  } catch (e) {
    if (e.name !== 'AbortError') alert('공유하지 못했습니다. [파일로 저장]을 써 주세요.');
  }
};
$('printBtn').onclick = () => {
  $('save').close();
  render();
  document.title = fileBase(current()); // PDF 파일 이름이 된다
  print();
};
addEventListener('beforeprint', render);
for (const b of document.querySelectorAll('dialog .close')) b.onclick = () => b.closest('dialog').close();
for (const d of document.querySelectorAll('dialog')) d.onclick = e => { if (e.target === d) d.close(); };

/* ---------- 시작 ---------- */
(async () => {
  let last;
  try {
    db = await openDb();
    const docs = (await store('readonly', s => s.getAll())).sort((a, b) => b.updated - a.updated);
    const draft = JSON.parse(localStorage.getItem(DRAFT));
    if (draft && !docs.some(d => d.id === draft.id && d.updated >= draft.updated)) {
      await store('readwrite', s => s.put(draft));
      last = draft;
    }
    localStorage.removeItem(DRAFT);
    last ||= docs.find(d => d.id === localStorage.getItem(LAST)) || docs[0];
  } catch {
    status('이 브라우저는 글을 보관하지 못합니다', true);
  }
  const bad = $('status').textContent;
  show(last || blank());
  if (bad) status(bad, true);
  ta.readOnly = nameBox.readOnly = false;
  navigator.storage?.persist?.();
  navigator.serviceWorker?.register('sw.js');
})();
