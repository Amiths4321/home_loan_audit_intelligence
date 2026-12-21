"""Back up stored document objects (encrypted case files, object store) with a manifest.

    python scripts/backup_documents.py --src DIR [--src DIR ...] --dest DIR [--keep N]

Files are copied byte-for-byte (they are already encrypted at rest when
HERON_DATA_KEY is set). A manifest lists every file with its SHA-256 so a
restore can be verified. Source directories are only read.
"""
import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def backup(srcs, dest_root: Path, keep: int = 14) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = dest_root / f"documents_{stamp}"
    dest.mkdir(parents=True)
    files = []
    for i, src in enumerate(srcs):
        src = Path(src)
        if not src.is_dir():
            continue
        for f in sorted(p for p in src.rglob("*") if p.is_file()):
            rel = Path(f"src{i}") / f.relative_to(src)
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
            if _sha(target) != _sha(f):
                raise SystemExit(f"copy verification failed: {f.name}")
            files.append({"path": rel.as_posix(), "sha256": _sha(target), "bytes": target.stat().st_size})
    (dest / "manifest.json").write_text(json.dumps({"created": stamp, "files": files}, indent=1))
    for old in sorted(dest_root.glob("documents_*"))[: -max(keep, 1)]:
        shutil.rmtree(old)
    return dest


def verify(dest: Path) -> int:
    m = json.loads((dest / "manifest.json").read_text())
    bad = [f["path"] for f in m["files"] if not (dest / f["path"]).is_file() or _sha(dest / f["path"]) != f["sha256"]]
    return len(bad)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", action="append", required=True)
    ap.add_argument("--dest", required=True)
    ap.add_argument("--keep", type=int, default=14)
    a = ap.parse_args()
    d = backup(a.src, Path(a.dest), a.keep)
    bad = verify(d)
    print(f"document backup {'ok' if not bad else 'FAILED'}: {d} ({bad} mismatches)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
