import subprocess
import sys
from pathlib import Path

import pytest

from mdeditor import update


def test_parse_and_compare_versions():
    assert update.parse_version('[project]\nname = "x"\nversion = "0.13.0"\n') == "0.13.0"
    assert update.parse_version("no version") is None
    assert update.is_newer("0.10.0", "0.9.2")
    assert not update.is_newer("0.12.0", "0.12.0")


def test_dev_run_is_not_auto_updated():
    assert update.install_kind() == "dev"  # 테스트는 .venv에서 돈다


def _fake_uv(tmp_path: Path, fail_upgrade: bool) -> tuple[Path, Path]:
    log = tmp_path / "uv.log"
    uv = tmp_path / "uv.cmd"
    fail = 'if "%2"=="upgrade" exit /b 1\r\n' if fail_upgrade else ""
    uv.write_text(f'@echo off\r\necho %*>>"{log}"\r\n{fail}exit /b 0\r\n', encoding="utf-8")
    return uv, log


def _run_script(tmp_path: Path, uv: Path) -> None:
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()  # 이미 끝난 mdEditor 대신
    script = tmp_path / "up.cmd"
    script.write_text(update.updater_script(uv, dead.pid, None), encoding="utf-8", newline="")
    subprocess.run(["cmd.exe", "/c", str(script)], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 명령 창")
def test_updater_script_upgrades(tmp_path: Path):
    uv, log = _fake_uv(tmp_path, fail_upgrade=False)
    _run_script(tmp_path, uv)
    lines = log.read_text(encoding="utf-8").split("\n")
    assert lines[0].strip() == "tool upgrade --python 3.13 markdown-editor"
    assert "install" not in log.read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 명령 창")
def test_updater_script_reinstalls_when_upgrade_fails(tmp_path: Path):
    uv, log = _fake_uv(tmp_path, fail_upgrade=True)
    _run_script(tmp_path, uv)
    text = log.read_text(encoding="utf-8")
    assert "tool upgrade --python 3.13 markdown-editor" in text
    assert "tool install --force --python 3.13 git+https://github.com/KimJin777/markDown" in text


def _fake_tool(tmp_path: Path) -> tuple[Path, Path]:
    tool = tmp_path / "tools" / "markdown-editor"
    tool.mkdir(parents=True)
    (tool / "old.txt").write_text("v-old", encoding="utf-8")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "mdEditor.exe"
    exe.write_text("old-exe", encoding="utf-8")
    return tool, exe


def _run_with_tool(tmp_path: Path, uv: Path, tool: Path, exe: Path) -> None:
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    script = tmp_path / "up.cmd"
    script.write_text(update.updater_script(uv, dead.pid, None, tool, exe), encoding="utf-8", newline="")
    subprocess.run(["cmd.exe", "/c", str(script)], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 명령 창")
def test_failed_reinstall_restores_old_install(tmp_path: Path):
    tool, exe = _fake_tool(tmp_path)
    log = tmp_path / "uv.log"
    uv = tmp_path / "uv.cmd"
    # upgrade 실패, install은 반쯤 깔다 실패(uv처럼 실행 명령을 지우고 덜 된 폴더를 남김)
    uv.write_text(
        f'@echo off\r\necho %*>>"{log}"\r\nif "%2"=="upgrade" exit /b 1\r\n'
        f'mkdir "{tool}" 2>nul\r\necho half>"{tool / 'half.txt'}"\r\ndel "{exe}"\r\nexit /b 1\r\n',
        encoding="utf-8",
    )
    _run_with_tool(tmp_path, uv, tool, exe)
    assert "tool install --force" in log.read_text(encoding="utf-8")
    assert (tool / "old.txt").read_text(encoding="utf-8") == "v-old"
    assert not (tool / "half.txt").exists()
    assert exe.read_text(encoding="utf-8") == "old-exe"
    assert not Path(str(tool) + update.BACKUP_SUFFIX).exists()
    assert not Path(str(exe) + update.BACKUP_SUFFIX).exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 명령 창")
def test_successful_reinstall_removes_backup(tmp_path: Path):
    tool, exe = _fake_tool(tmp_path)
    uv, log = _fake_uv(tmp_path, fail_upgrade=True)
    _run_with_tool(tmp_path, uv, tool, exe)
    assert "tool install --force" in log.read_text(encoding="utf-8")
    assert not Path(str(tool) + update.BACKUP_SUFFIX).exists()
    assert not Path(str(exe) + update.BACKUP_SUFFIX).exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 명령 창")
def test_locked_install_is_not_reinstalled(tmp_path: Path):
    tool, exe = _fake_tool(tmp_path)
    uv, log = _fake_uv(tmp_path, fail_upgrade=True)
    held = (tool / "old.txt").open("r")  # 남은 프로세스가 파일을 잡고 있으면 폴더를 못 옮긴다
    try:
        _run_with_tool(tmp_path, uv, tool, exe)
    finally:
        held.close()
    assert "install" not in log.read_text(encoding="utf-8").replace("tool upgrade", "")
    assert (tool / "old.txt").exists()
