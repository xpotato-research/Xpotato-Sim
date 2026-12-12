"""連続記録は1試行1ハンドルで追記し、終了前でも書込済みの行を読める。"""
from hashlib import sha256
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from xpotato_sim.runtime.experiment.continuous_record import ContinuousRecord
from xpotato_sim.runtime.scene.objects import canonical


def test_visible_rows_keep_identity_order_bytes_and_sync(tmp_path, monkeypatch):
    sync = os.fsync
    calls = []

    def observe(fd):
        calls.append(fd)
        sync(fd)

    monkeypatch.setattr(os, "fsync", observe)
    recorder = SimpleNamespace(directory=tmp_path)
    record = ContinuousRecord(recorder, {"epoch": "fixed"})
    stream = record._stream
    with pytest.raises(FileExistsError):
        ContinuousRecord(recorder, {"epoch": "fixed"})
    expected = b""
    for index, kind in enumerate(("input", "tick", "terminal")):
        values = {"host_monotonic_s": 1.125 + index / 60, "tick": index}
        record.append(kind, **values)
        expected += canonical({"schema_version": "trial-continuous/v1", "epoch": "fixed",
                               "kind": kind, **values}) + b"\n"
        assert record._stream is stream and not stream.closed
        assert record.path.read_bytes() == expected
    assert record.finish() == {"file": "samples.jsonl", "sha256": sha256(expected).hexdigest(),
                               "bytes": len(expected)}
    assert stream.closed and calls and not record.path.exists()
    assert (tmp_path / "samples.jsonl").read_bytes() == expected


def test_abrupt_process_exit_leaves_complete_pending_row(tmp_path):
    code = """
import os, sys
from pathlib import Path
from types import SimpleNamespace
from xpotato_sim.runtime.experiment.continuous_record import ContinuousRecord
record = ContinuousRecord(SimpleNamespace(directory=Path(sys.argv[1])), {})
record.append("input", tick=7)
os._exit(23)
"""
    child = subprocess.run([sys.executable, "-c", code, str(tmp_path)], timeout=20,
                           env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
    assert child.returncode == 23
    assert (tmp_path / "samples.jsonl.pending").read_bytes() == (
        canonical({"schema_version": "trial-continuous/v1", "kind": "input", "tick": 7}) + b"\n")
    assert not (tmp_path / "samples.jsonl").exists()


def test_tampered_pending_record_not_published(tmp_path):
    record = ContinuousRecord(SimpleNamespace(directory=tmp_path), {})
    record.append("input", tick=0)
    with record.path.open("ab") as other:
        other.write(b"x")
    record.append("tick", tick=1)
    with pytest.raises(OSError, match="read-back mismatch"):
        record.finish()
    assert record._stream.closed and not (tmp_path / "samples.jsonl").exists()


def test_recording_failure_closes_pending_stream(tmp_path):
    from tests.runtime.test_research_spring_demo import prepared, start, message

    runner, ticket, clock = prepared(tmp_path)
    try:
        start(runner, ticket, clock)
        record = runner._continuous
        record.size = 64 * 1024 * 1024
        with pytest.raises(OSError, match="bound"):
            runner.ingest(ticket, message(1), received_at_s=clock())
        assert runner.status == "recording_failed" and record._stream.closed
        assert record.path.exists() and not record.path.with_name("samples.jsonl").exists()
    finally:
        runner.close()
