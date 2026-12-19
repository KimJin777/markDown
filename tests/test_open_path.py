from mdeditor.app import paths_from_text


def test_paths_from_pasted_text():
    text = '"C:\\dev\\a b\\x.md"\n  C:\\dev\\docs  \n\n<D:/y.md>\nfile:///C:/dev/%ED%95%9C%EA%B8%80/z.md\n\'\\\\server\\share\\w.md\''
    assert paths_from_text(text) == [
        "C:\\dev\\a b\\x.md",
        "C:\\dev\\docs",
        "D:/y.md",
        "C:/dev/한글/z.md",
        "\\\\server\\share\\w.md",
    ]
    assert paths_from_text("  \n\n") == []
