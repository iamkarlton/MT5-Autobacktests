"""Tests for src.mt5.launcher.

We never invoke a real `terminal64.exe` — `_spawn` is monkeypatched to
return a FakePopen, and psutil.process_iter is monkeypatched to return
fake process records.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import psutil
import pytest

from mt5 import launcher
from mt5.launcher import (
    MT5RunResult,
    is_mt5_process_running,
    kill_mt5_process,
    run_mt5_batch,
)
from utils.exceptions import MT5ExecutionError


# --- Fakes ------------------------------------------------------------------


class FakePopen:
    """Stand-in for subprocess.Popen used by run_mt5_batch.

    Behaviour controlled via constructor args:
      returncode  : exit code to surface
      stdout      : bytes to return from communicate()
      stderr      : bytes to return from communicate()
      timeout_once: raise TimeoutExpired on the first communicate() call,
                    succeed on the second (mirrors real Popen after .kill()).
    """

    def __init__(
        self,
        returncode: int = 0,
        stdout: bytes = b"",
        stderr: bytes = b"",
        timeout_once: bool = False,
    ) -> None:
        self.pid = 9999
        self._returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self._timeout_once = timeout_once
        self._communicate_calls = 0
        self.returncode: int | None = None
        self.killed = False

    def communicate(self, timeout: float | None = None):
        self._communicate_calls += 1
        if self._timeout_once and self._communicate_calls == 1:
            raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout)
        self.returncode = self._returncode if not self.killed else -9
        return self._stdout, self._stderr

    def kill(self) -> None:
        self.killed = True


class FakeProc:
    """Stand-in for a psutil.Process record."""

    def __init__(self, pid: int, name: str, exe: str | None) -> None:
        self.pid = pid
        self.info = {"pid": pid, "name": name, "exe": exe}
        self.terminated = False
        self.force_killed = False
        self._alive = True

    def terminate(self) -> None:
        self.terminated = True
        self._alive = False  # cooperative shutdown

    def kill(self) -> None:
        self.force_killed = True
        self._alive = False

    def wait(self, timeout: float | None = None) -> int:
        return 0


# --- Fixtures ---------------------------------------------------------------


@pytest.fixture
def fake_instance(tmp_path: Path) -> Path:
    """Create a fake portable MT5 instance with a stub terminal64.exe and ini."""
    instance = tmp_path / "mt5_test"
    instance.mkdir()
    (instance / "terminal64.exe").write_bytes(b"stub")
    return instance


@pytest.fixture
def fake_ini(fake_instance: Path) -> Path:
    p = fake_instance / "job.ini"
    p.write_text("[Tester]\n", encoding="utf-16")
    return p


@pytest.fixture
def spy_spawn(monkeypatch):
    """Replace _spawn; record the command and return the FakePopen handed in.

    Usage:
        captured = spy_spawn(FakePopen(returncode=0))
        ...
        assert captured["cmd"][0].endswith("terminal64.exe")
    """
    captured: dict = {}

    def _install(fake: FakePopen):
        def _fake_spawn(cmd, cwd=None):
            captured["cmd"] = list(cmd)
            captured["cwd"] = cwd
            return fake
        monkeypatch.setattr(launcher, "_spawn", _fake_spawn)
        return captured

    return _install


# --- MT5RunResult -----------------------------------------------------------


def test_mt5runresult_defaults() -> None:
    r = MT5RunResult(success=True)
    assert r.success is True
    assert r.return_code is None
    assert r.timed_out is False
    assert r.stdout == ""
    assert r.error_message is None


# --- Pre-flight -------------------------------------------------------------


def test_missing_instance_dir_raises(tmp_path: Path) -> None:
    with pytest.raises(MT5ExecutionError, match="instance directory"):
        run_mt5_batch(tmp_path / "nope", tmp_path / "x.ini", timeout_seconds=10)


def test_missing_terminal_raises(tmp_path: Path) -> None:
    inst = tmp_path / "mt5"
    inst.mkdir()
    (inst / "dummy.txt").write_text("x")
    ini = tmp_path / "job.ini"
    ini.write_text("x")
    with pytest.raises(MT5ExecutionError, match="No terminal executable"):
        run_mt5_batch(inst, ini, timeout_seconds=10)


def test_missing_ini_raises(fake_instance: Path) -> None:
    with pytest.raises(MT5ExecutionError, match="INI file not found"):
        run_mt5_batch(fake_instance, fake_instance / "absent.ini", timeout_seconds=10)


@pytest.mark.parametrize("bad", [0, -1, None])
def test_invalid_timeout_raises(fake_instance: Path, fake_ini: Path, bad) -> None:
    with pytest.raises(MT5ExecutionError, match="timeout_seconds"):
        run_mt5_batch(fake_instance, fake_ini, timeout_seconds=bad)  # type: ignore[arg-type]


# --- Happy path -------------------------------------------------------------


def test_spawn_cwd_points_to_staged_ini_dir(
    fake_instance: Path, fake_ini: Path, spy_spawn
) -> None:
    """cwd matters: MT5 resolves /config:<filename> against the process cwd.
    The launcher must set cwd to where the staged .ini was placed."""
    captured = spy_spawn(FakePopen(returncode=0))
    run_mt5_batch(fake_instance, fake_ini, timeout_seconds=10)
    assert captured.get("cwd") is not None
    cwd = Path(captured["cwd"])
    # Must be the MQL5/Profiles/Tester/ dir of the instance.
    assert cwd == fake_instance / "MQL5" / "Profiles" / "Tester"
    # And the file referenced by /config: must actually exist there at spawn time.
    staged_name = captured["cmd"][2][len("/config:"):]
    # (Note: by the time the test inspects, run_mt5_batch has already cleaned up
    # the staged file. We can't verify presence post-hoc, but we can verify the
    # path structure.)
    assert " " not in staged_name


def test_successful_run(fake_instance: Path, fake_ini: Path, spy_spawn) -> None:
    captured = spy_spawn(FakePopen(returncode=0, stdout=b"ok\n", stderr=b""))
    result = run_mt5_batch(fake_instance, fake_ini, timeout_seconds=30)
    assert result.success is True
    assert result.return_code == 0
    assert result.error_message is None
    assert "ok" in result.stdout
    assert result.duration_seconds is not None and result.duration_seconds >= 0
    assert result.started_at and result.finished_at
    # Command shape: the launcher stages the .ini under MQL5/Profiles/Tester/
    # and passes /config:<staged_filename> (no path, no spaces) to MT5.
    cmd = captured["cmd"]
    assert cmd[0].endswith("terminal64.exe")
    assert cmd[1] == "/portable"
    assert cmd[2].startswith("/config:")
    staged_name = cmd[2][len("/config:"):]
    assert staged_name.endswith(".ini")
    assert " " not in staged_name  # whole point of staging: no spaces
    # Original ini stays where the caller put it.
    assert fake_ini.is_file()


def test_waits_for_delayed_terminal_before_cleaning_staged_config(
    tmp_path: Path,
    fake_instance: Path,
    spy_spawn,
    monkeypatch,
) -> None:
    report = tmp_path / "report.html"
    ini = tmp_path / "delayed.ini"
    ini.write_text(
        f"[Tester]\nReport={report}\n",
        encoding="utf-16",
    )
    captured = spy_spawn(FakePopen(returncode=0))
    waited: dict[str, bool] = {}

    class _DelayedTerminal:
        pid = 12345

        def wait(self, timeout=None):
            staged_name = captured["cmd"][2][len("/config:"):]
            staged_path = Path(captured["cwd"]) / staged_name
            waited["staged_present"] = staged_path.is_file()
            report.write_text("<html>done</html>", encoding="utf-8")
            return 0

    monkeypatch.setattr(
        launcher,
        "_wait_for_delayed_terminal",
        lambda *args, **kwargs: _DelayedTerminal(),
    )

    result = run_mt5_batch(fake_instance, ini, timeout_seconds=10)

    assert result.success is True
    assert waited["staged_present"] is True
    staged_name = captured["cmd"][2][len("/config:"):]
    assert not (Path(captured["cwd"]) / staged_name).exists()


def test_delayed_terminal_wait_stops_when_report_appears(
    fake_instance: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    report = tmp_path / "report.html"
    report.write_text("<html>done</html>", encoding="utf-8")

    def _unexpected_process_scan(*args, **kwargs):
        raise AssertionError("process scan must stop once the report exists")

    monkeypatch.setattr(psutil, "process_iter", _unexpected_process_scan)

    relaunched = launcher._wait_for_delayed_terminal(
        fake_instance,
        exclude_pid=9999,
        deadline=float("inf"),
        report_paths=(report,),
    )

    assert relaunched is None


def test_command_handles_paths_with_spaces(tmp_path: Path, spy_spawn) -> None:
    inst = tmp_path / "MT5 with space"
    inst.mkdir()
    (inst / "terminal64.exe").write_bytes(b"stub")
    ini = inst / "my job.ini"
    ini.write_text("x")
    spy_spawn(FakePopen(returncode=0))
    result = run_mt5_batch(inst, ini, timeout_seconds=10)
    assert result.success is True


# --- Failure modes ----------------------------------------------------------


def test_non_zero_exit_marks_failure(fake_instance: Path, fake_ini: Path, spy_spawn) -> None:
    spy_spawn(FakePopen(returncode=3, stderr=b"boom"))
    result = run_mt5_batch(fake_instance, fake_ini, timeout_seconds=10)
    assert result.success is False
    assert result.return_code == 3
    assert "exit code 3" in (result.error_message or "")
    assert "boom" in result.stderr


def test_timeout_kills_and_returns_failure(
    fake_instance: Path, fake_ini: Path, spy_spawn, monkeypatch
) -> None:
    fake = FakePopen(timeout_once=True, stdout=b"partial")
    spy_spawn(fake)
    # Stub out the kill safety net so we don't hit real psutil.
    monkeypatch.setattr(launcher, "kill_mt5_process", lambda **_: 0)
    result = run_mt5_batch(fake_instance, fake_ini, timeout_seconds=1)
    assert result.success is False
    assert result.timed_out is True
    assert "timeout after 1s" in (result.error_message or "")
    assert fake.killed is True


def test_spawn_exception_returns_failure(
    fake_instance: Path, fake_ini: Path, monkeypatch
) -> None:
    def _boom(cmd, cwd=None):
        raise RuntimeError("cannot fork")
    monkeypatch.setattr(launcher, "_spawn", _boom)
    result = run_mt5_batch(fake_instance, fake_ini, timeout_seconds=10)
    assert result.success is False
    assert "exception during MT5 spawn" in (result.error_message or "")


def test_communicate_exception_returns_failure(
    fake_instance: Path, fake_ini: Path, monkeypatch
) -> None:
    class BoomPopen(FakePopen):
        def communicate(self, timeout=None):
            raise OSError("pipe broke")
    monkeypatch.setattr(launcher, "_spawn", lambda cmd, cwd=None: BoomPopen())
    result = run_mt5_batch(fake_instance, fake_ini, timeout_seconds=10)
    assert result.success is False
    assert "exception during MT5 run" in (result.error_message or "")


# --- Log file ---------------------------------------------------------------


def test_log_file_written_when_log_path_given(
    tmp_path: Path, fake_instance: Path, fake_ini: Path, spy_spawn
) -> None:
    spy_spawn(FakePopen(returncode=0, stdout=b"hello", stderr=b"warnings"))
    log_path = tmp_path / "logs" / "worker.log"
    run_mt5_batch(fake_instance, fake_ini, timeout_seconds=10, log_path=log_path)
    assert log_path.is_file()
    content = log_path.read_text(encoding="utf-8")
    assert "hello" in content
    assert "warnings" in content
    assert "started_at" in content
    assert "finished_at" in content
    assert "return_code" in content


def test_log_file_not_written_when_log_path_none(
    tmp_path: Path, fake_instance: Path, fake_ini: Path, spy_spawn
) -> None:
    spy_spawn(FakePopen(returncode=0))
    run_mt5_batch(fake_instance, fake_ini, timeout_seconds=10)
    # No path was supplied so nothing to assert beyond not crashing.
    # Sanity: tmp_path shouldn't gain new files attributable to the launcher.
    assert not any(p.name == "worker.log" for p in tmp_path.rglob("*"))


# --- psutil-based helpers ---------------------------------------------------


def _patch_proc_iter(monkeypatch, procs: list[FakeProc]) -> None:
    def _iter(attrs=None):
        return iter(procs)
    monkeypatch.setattr(psutil, "process_iter", _iter)


def test_is_mt5_process_running_finds_any(monkeypatch) -> None:
    _patch_proc_iter(
        monkeypatch,
        [
            FakeProc(1, "explorer.exe", r"C:\Windows\explorer.exe"),
            FakeProc(2, "terminal64.exe", r"C:\mt5\terminal64.exe"),
        ],
    )
    assert is_mt5_process_running() is True


def test_is_mt5_process_running_returns_false_when_none(monkeypatch) -> None:
    _patch_proc_iter(
        monkeypatch,
        [FakeProc(1, "chrome.exe", r"C:\chrome.exe")],
    )
    assert is_mt5_process_running() is False


def test_is_mt5_process_running_filters_by_instance(
    monkeypatch, tmp_path: Path
) -> None:
    inst_a = tmp_path / "mt5_01"
    inst_a.mkdir()
    inst_b = tmp_path / "mt5_02"
    inst_b.mkdir()
    exe_a = inst_a / "terminal64.exe"
    exe_b = inst_b / "terminal64.exe"
    exe_a.write_bytes(b"x")
    exe_b.write_bytes(b"x")
    _patch_proc_iter(
        monkeypatch,
        [
            FakeProc(1, "terminal64.exe", str(exe_b)),
        ],
    )
    assert is_mt5_process_running(inst_a) is False
    assert is_mt5_process_running(inst_b) is True


def test_is_mt5_process_running_rejects_prefix_collision(
    monkeypatch,
    tmp_path: Path,
) -> None:
    requested = tmp_path / "mt5_01"
    requested.mkdir()
    sibling = tmp_path / "mt5_01_old"
    sibling.mkdir()
    sibling_exe = sibling / "terminal64.exe"
    sibling_exe.write_bytes(b"x")
    _patch_proc_iter(
        monkeypatch,
        [FakeProc(1, "terminal64.exe", str(sibling_exe))],
    )

    assert is_mt5_process_running(requested) is False


def test_kill_mt5_process_terminates_matches(monkeypatch) -> None:
    procs = [
        FakeProc(1, "terminal64.exe", r"C:\mt5\terminal64.exe"),
        FakeProc(2, "terminal64.exe", r"C:\mt5\terminal64.exe"),
        FakeProc(3, "chrome.exe", r"C:\chrome.exe"),
    ]
    _patch_proc_iter(monkeypatch, procs)
    n = kill_mt5_process()
    assert n == 2
    assert procs[0].terminated and procs[1].terminated
    assert not procs[2].terminated


def test_kill_mt5_process_force_kills_survivors(monkeypatch) -> None:
    class Stubborn(FakeProc):
        def __init__(self):
            super().__init__(7, "terminal64.exe", r"C:\mt5\terminal64.exe")
            self._waits = 0

        def wait(self, timeout=None):
            self._waits += 1
            if self._waits == 1:
                # First wait (after terminate): ignore the polite request.
                raise psutil.TimeoutExpired(timeout)
            return 0  # second wait (after kill): comply

    p = Stubborn()
    _patch_proc_iter(monkeypatch, [p])
    n = kill_mt5_process()
    assert n == 1
    assert p.terminated is True
    assert p.force_killed is True


def test_kill_mt5_process_returns_zero_when_no_match(monkeypatch) -> None:
    _patch_proc_iter(monkeypatch, [FakeProc(1, "explorer.exe", r"C:\x.exe")])
    assert kill_mt5_process() == 0


# --- _stage_ini_for_mt5 (spaces-in-path workaround) ------------------------


def test_stage_ini_writes_to_profiles_tester(tmp_path: Path) -> None:
    """The staged .ini lands in <instance>/MQL5/Profiles/Tester/ with a safe name."""
    from mt5.launcher import _stage_ini_for_mt5
    instance = tmp_path / "mt5"
    instance.mkdir()
    src = tmp_path / "my job.ini"
    src.write_text(
        "[Tester]\nTestExpert=EA.ex5\nTestReport=C:\\path with spaces\\report.html\n",
        encoding="utf-16",
    )
    staged = _stage_ini_for_mt5(instance, src)
    assert staged.staged_ini.is_file()
    assert staged.staged_ini.parent == instance / "MQL5" / "Profiles" / "Tester"
    assert " " not in staged.staged_ini.name
    # Fallback target is inside MQL5/Files/
    assert staged.fallback_report.parent == instance / "MQL5" / "Files"
    assert " " not in staged.fallback_report.name
    # Original TestReport path was extracted for later recovery
    assert staged.original_report is not None
    assert "report.html" in staged.original_report.name
    # The staged ini is in the cleanup list
    assert staged.staged_ini in staged.cleanup_paths


def test_stage_ini_rewrites_testreport_line(tmp_path: Path) -> None:
    from mt5.launcher import _stage_ini_for_mt5
    instance = tmp_path / "mt5"
    instance.mkdir()
    src = tmp_path / "job.ini"
    src.write_text(
        "[Tester]\nTestExpert=EA.ex5\nTestReport=C:\\original\\report.html\n",
        encoding="utf-16",
    )
    staged = _stage_ini_for_mt5(instance, src)
    content = staged.staged_ini.read_text(encoding="utf-16")
    assert "C:\\original" not in content
    assert "TestReport=mt5re_" in content


def test_stage_ini_handles_non_utf16_source(tmp_path: Path) -> None:
    """Tolerate plain-ASCII .ini (used by some tests / hand-written files)."""
    from mt5.launcher import _stage_ini_for_mt5
    instance = tmp_path / "mt5"
    instance.mkdir()
    src = tmp_path / "ascii.ini"
    src.write_text("[Tester]\nTestExpert=EA.ex5\n", encoding="utf-8")
    staged = _stage_ini_for_mt5(instance, src)
    assert staged.staged_ini.is_file()
    assert staged.original_report is None


def test_stage_ini_also_stages_the_set_file(tmp_path: Path) -> None:
    """TestExpertParameters= must point to a path MT5 can read too —
    so the .set file is copied next to the staged .ini."""
    from mt5.launcher import _stage_ini_for_mt5
    instance = tmp_path / "mt5"
    instance.mkdir()
    # Original .set lives under a path with spaces.
    set_src = tmp_path / "path with spaces" / "params.set"
    set_src.parent.mkdir(parents=True)
    set_src.write_text("TakeProfit=100||10||50||300||Y\n", encoding="utf-8")
    src = tmp_path / "job.ini"
    src.write_text(
        f"[Tester]\nTestExpert=EA.ex5\n"
        f"TestExpertParameters={set_src}\n"
        f"TestReport=C:\\space dir\\report.html\n",
        encoding="utf-16",
    )
    staged = _stage_ini_for_mt5(instance, src)
    content = staged.staged_ini.read_text(encoding="utf-16")
    # Absolute path with spaces is gone from the staged ini
    assert str(set_src) not in content
    # And a short relative name is in its place
    assert "TestExpertParameters=mt5re_" in content
    # The staged .set lives in the cleanup list AND on disk
    staged_set_paths = [p for p in staged.cleanup_paths if p.suffix == ".set"]
    assert len(staged_set_paths) == 1
    assert staged_set_paths[0].is_file()
    assert staged_set_paths[0].read_text(encoding="utf-8").startswith("TakeProfit=")


def test_stage_ini_skips_set_staging_if_source_missing(tmp_path: Path) -> None:
    """If the .set referenced doesn't exist, leave the line as-is rather than crash."""
    from mt5.launcher import _stage_ini_for_mt5
    instance = tmp_path / "mt5"
    instance.mkdir()
    src = tmp_path / "job.ini"
    src.write_text(
        "[Tester]\nTestExpertParameters=C:\\does\\not\\exist.set\n",
        encoding="utf-16",
    )
    staged = _stage_ini_for_mt5(instance, src)
    content = staged.staged_ini.read_text(encoding="utf-16")
    # Original line preserved (MT5 will error itself but at least we don't pre-crash)
    assert "TestExpertParameters=C:\\does\\not\\exist.set" in content
    # No .set in cleanup
    assert not any(p.suffix == ".set" for p in staged.cleanup_paths)


def test_recover_report_moves_file_back(tmp_path: Path) -> None:
    """When MT5 wrote the report into MQL5/Files/, recover it to original path."""
    from mt5.launcher import _recover_report
    fallback = tmp_path / "MQL5" / "Files" / "x.html"
    fallback.parent.mkdir(parents=True)
    fallback.write_text("<html>OK</html>", encoding="utf-8")
    original = tmp_path / "runs" / "out" / "deep" / "report.html"
    _recover_report(fallback, original)
    assert original.is_file()
    assert original.read_text(encoding="utf-8") == "<html>OK</html>"
    # Fallback removed after recovery
    assert not fallback.exists()


def test_recover_report_silent_when_nothing_to_recover(tmp_path: Path) -> None:
    from mt5.launcher import _recover_report
    # Fallback doesn't exist
    _recover_report(tmp_path / "missing.html", tmp_path / "dest.html")
    assert not (tmp_path / "dest.html").exists()
    # Original is None
    _recover_report(tmp_path / "anything.html", None)  # noqa: just shouldn't raise


def test_recover_report_accepts_htm_extension(tmp_path: Path) -> None:
    """MT5 sometimes writes `.htm` instead of `.html`. Recovery must find it."""
    from mt5.launcher import _recover_report
    files_dir = tmp_path / "MQL5" / "Files"
    files_dir.mkdir(parents=True)
    # The file is .htm even though we asked for .html
    (files_dir / "mt5re_42.htm").write_text("<html>hi</html>", encoding="utf-8")
    dest = tmp_path / "runs" / "out" / "report.html"
    _recover_report(files_dir / "mt5re_42.html", dest)
    assert dest.is_file()


def test_recover_report_finds_in_tester_cache(tmp_path: Path) -> None:
    """MT5 builds sometimes drop the report under Tester/cache/reports/."""
    from mt5.launcher import _recover_report
    files_dir = tmp_path / "MQL5" / "Files"
    files_dir.mkdir(parents=True)
    cache_dir = tmp_path / "Tester" / "cache" / "reports"
    cache_dir.mkdir(parents=True)
    (cache_dir / "mt5re_99.htm").write_text("<html>cached</html>", encoding="utf-8")
    dest = tmp_path / "out" / "report.html"
    _recover_report(files_dir / "mt5re_99.html", dest)
    assert dest.is_file()
    assert "cached" in dest.read_text(encoding="utf-8")


def test_recover_report_finds_html_xml_at_instance_root(tmp_path: Path) -> None:
    """MT5 sometimes writes `<name>.html.xml` directly under the instance root
    (the quirk: appends .xml to whatever Report= said + uses instance root
    instead of MQL5/Files)."""
    from mt5.launcher import _recover_report
    files_dir = tmp_path / "MQL5" / "Files"
    files_dir.mkdir(parents=True)
    # The file is at instance root with double extension
    (tmp_path / "mt5re_42.html.xml").write_text(
        "<?xml version='1.0'?><Workbook/>", encoding="utf-8"
    )
    dest = tmp_path / "runs" / "out" / "report.html"
    _recover_report(files_dir / "mt5re_42.html", dest)
    assert dest.is_file()
    assert "<Workbook" in dest.read_text(encoding="utf-8")


def test_recover_report_finds_xml_in_instance_root(tmp_path: Path) -> None:
    """Bare .xml extension under instance root."""
    from mt5.launcher import _recover_report
    files_dir = tmp_path / "MQL5" / "Files"
    files_dir.mkdir(parents=True)
    (tmp_path / "mt5re_77.xml").write_text("<Report/>", encoding="utf-8")
    dest = tmp_path / "out" / "report.html"
    _recover_report(files_dir / "mt5re_77.html", dest)
    assert dest.is_file()


def test_recover_report_does_not_claim_unrelated_recent_html(tmp_path: Path) -> None:
    """A report from another run must never be attributed by recency alone."""
    from mt5.launcher import _recover_report
    files_dir = tmp_path / "MQL5" / "Files"
    files_dir.mkdir(parents=True)
    unrelated = files_dir / "Strategy Tester Report.htm"
    unrelated.write_text("<html>x</html>", encoding="utf-8")
    dest = tmp_path / "out" / "report.html"
    _recover_report(files_dir / "mt5re_unknown.html", dest)
    assert not dest.exists()
    assert unrelated.is_file()
