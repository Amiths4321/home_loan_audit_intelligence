"""Private scratch folders for document work (OCR images, staging). Restrictive permissions, always removed.

On Windows the folder inheritance is removed and only the current account is granted access. This
limits access for other standard users on the same machine. It does not protect against an
administrator or against code running as the same account. See docs/security/ENCRYPTION_REMEDIATION_PLAN.md.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def _restrict(path: Path) -> None:
    if os.name == "nt":
        user = os.environ.get("USERNAME", "")
        domain = os.environ.get("USERDOMAIN", "")
        principal = f"{domain}\\{user}" if domain else user
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{principal}:(OI)(CI)F"],
            check=True, capture_output=True,
        )
    else:
        os.chmod(path, 0o700)


@contextlib.contextmanager
def private_tempdir(prefix: str = "heron_work_"):
    """Yield a restricted folder that is deleted on exit, even when processing fails."""
    path = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        _restrict(path)
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)
