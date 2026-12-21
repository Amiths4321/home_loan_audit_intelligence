import json
import subprocess
import sys
from pathlib import Path

from scripts import backup_documents as bd

ROOT = Path(__file__).resolve().parent.parent


def test_document_backup_manifest_and_tamper_detection(tmp_path):
    src = tmp_path / "src"
    (src / "c1").mkdir(parents=True)
    (src / "c1" / "a.bin").write_bytes(b"HERONENC1:abc")
    before = (src / "c1" / "a.bin").read_bytes()
    d = bd.backup([src], tmp_path / "out")
    assert bd.verify(d) == 0
    assert (src / "c1" / "a.bin").read_bytes() == before  # source untouched
    m = json.loads((d / "manifest.json").read_text())
    assert len(m["files"]) == 1
    (d / m["files"][0]["path"]).write_bytes(b"tampered")
    assert bd.verify(d) == 1


def test_document_backup_retention(tmp_path):
    src = tmp_path / "s"
    src.mkdir()
    (src / "f").write_bytes(b"x")
    import time
    for _ in range(3):
        bd.backup([src], tmp_path / "o", keep=2)
        time.sleep(1.1)
    assert len(list((tmp_path / "o").glob("documents_*"))) == 2


def test_health_monitor_flags_unreachable_api():
    r = subprocess.run(
        [sys.executable, "scripts/health_monitor.py", "--api", "http://127.0.0.1:1"],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 1 and "FAIL /ready" in r.stdout
