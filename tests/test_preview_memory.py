"""뷰어 메모리 대책을 실제 내장 Chrome으로 확인한다(따로 띄운 프로세스에서 — 사용자 설정과 분리)."""

import json
import subprocess
import sys
import textwrap
from pathlib import Path

SCRIPT = textwrap.dedent(
    r"""
    import json, os, sys
    from pathlib import Path
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWebEngineCore import QWebEngineScript
    from PySide6.QtWidgets import QApplication
    import mdeditor.app as A

    DATA = Path(sys.argv[1])
    A.QSettings = lambda *a, **k: QSettings(str(DATA / "settings.ini"), QSettings.Format.IniFormat)
    app = QApplication([])
    win = A.MainWindow(); win.autosave_timer.stop(); win.show()
    out = {}
    js = lambda code, cb, world=0: win.preview_page.runJavaScript(code, world, cb)
    later = lambda ms, f: QTimer.singleShot(ms, f)

    def done():
        (DATA / "out.json").write_text(json.dumps(out), encoding="utf-8"); os._exit(0)

    def s1():  # 문서 속 스크립트가 gc를 보는지
        win.open_paths([str(DATA / "doc.md")]); later(3000, s2)
    def s2():
        js("document.title", lambda t: (out.__setitem__("doc_script_sees", t), s3()))
    def s3():
        js("typeof gc", lambda t: (out.__setitem__("main_world", t), s4()))
    def s4():
        js("typeof gc", lambda t: (out.__setitem__("app_world", t), s5()), QWebEngineScript.ScriptWorldId.ApplicationWorld)
    def s5():  # 뷰어에서 고친 글이 원본에 넘어가기 전에 새로 만들기가 시작돼도 잃지 않는지 + 위치 유지
        win.viewer_edit_action.setChecked(True); win.sync_action.setChecked(False)
        out["pid0"] = win.preview_page.renderProcessPid()
        js("C().focus(); const p = document.querySelectorAll('#content p')[40];"
           "const r = document.createRange(); r.setStart(p.firstChild, 0); r.collapse(true);"
           "const s = getSelection(); s.removeAllRanges(); s.addRange(r); 1", lambda _r: later(300, s5b))
    def s5b():  # 커서가 들어간 뒤(selectionchange) 글자를 넣는다. 원본으로 넘어가기(0.3초) 전에 곧바로 새로 만들기
        js("document.execCommand('insertText', false, 'ZQZ'); pendingEdits.size",
           lambda n: (out.__setitem__("pending", n), s6()))
    def s6():  # 고친 자리에서 다른 곳으로 스크롤한 위치(새로 만들기 직전 값)
        js("window.scrollTo(0, 1500); window.scrollY", lambda y: (out.__setitem__("y0", y), s6b()))
    def s6b():
        A.PREVIEW_MEM_LIMIT_MB = 1  # 바로 새로 만들게
        win.render_preview(); later(6000, s7)
        later(1500, lambda: setattr(A, "PREVIEW_MEM_LIMIT_MB", 2048))
    def s7():
        out["pid1"] = win.preview_page.renderProcessPid()
        out["edited"] = "ZQZ" in win.current.qdoc.toPlainText()
        js("window.scrollY", lambda y: (out.__setitem__("y", y), done()))

    later(2500, s1); later(60000, lambda: os._exit(1))
    app.exec()
    """
)


def test_gc_hidden_from_document_and_recycle_keeps_edits(tmp_path: Path):
    body = "\n\n".join(f"문단 {i} " + "가나다 " * 30 for i in range(80))
    (tmp_path / "doc.md").write_text('<img src="none.png" onerror="document.title = typeof gc">\n\n' + body, encoding="utf-8")
    (tmp_path / "t.py").write_text(SCRIPT, encoding="utf-8")
    subprocess.run([sys.executable, str(tmp_path / "t.py"), str(tmp_path)], timeout=90, check=True)
    out = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert out["doc_script_sees"] == "undefined"  # 문서 속 스크립트는 gc를 못 부른다
    assert out["main_world"] == "undefined"
    assert out["app_world"] == "function"  # 프로그램만 따로 떨어진 세계에서 부른다
    assert out["pending"] >= 1  # 아직 원본에 안 넘어간 뷰어 수정이 있는 채로
    assert out["pid1"] != out["pid0"]  # 새로 만들어졌고
    assert out["edited"]  # 그 수정은 원본에 들어갔고
    assert out["y0"] > 1000 and abs(out["y"] - out["y0"]) < 2  # 새로 만들기 직전에 보던 위치 그대로
