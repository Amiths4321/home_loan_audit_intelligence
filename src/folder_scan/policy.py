"""Folder-selection policy: only permitted roots, never links, never system or application folders."""
from __future__ import annotations

import os
from pathlib import Path

FILE_ATTRIBUTE_REPARSE_POINT = 0x400
SYSTEM_PARTS = {"$recycle.bin", "system volume information", "appdata"}


def system_roots() -> list[Path]:
    """Windows system and program folders, read from the environment (never scanned)."""
    names = ["SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData"]
    found = []
    for name in names:
        value = os.environ.get(name)
        if value:
            found.append(Path(value).resolve())
    if not found:
        found = [Path("C:/Windows"), Path("C:/Program Files"), Path("C:/Program Files (x86)"), Path("C:/ProgramData")]
    return found


class PolicyError(PermissionError):
    """The folder may not be used. The message is safe to show to the user."""


def parse_roots(value: str | None) -> list[Path]:
    """HERON_SCAN_ROOTS is a semicolon-separated list of folders users may audit."""
    roots = []
    for part in (value or "").split(";"):
        part = part.strip()
        if part:
            roots.append(Path(part).resolve())
    return roots


def is_link(path: Path | str) -> bool:
    p = str(path)
    if os.path.islink(p):
        return True
    try:
        attrs = getattr(os.lstat(p), "st_file_attributes", 0)
    except OSError:
        return True
    return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def validate_folder(selected: str, roots: list[Path], application_root: Path) -> Path:
    if not roots:
        raise PolicyError("No scan folders are permitted. An administrator must set HERON_SCAN_ROOTS.")
    raw = Path(selected)
    if not raw.is_dir():
        raise PolicyError("The selected folder does not exist or is not a folder.")
    # Every component from the permitted root down to the selection must be a real folder, not a link.
    if is_link(raw):
        raise PolicyError("Symbolic links and junctions cannot be used as scan folders.")
    resolved = raw.resolve()
    permitted = [r for r in roots if _inside(resolved, r)]
    if not permitted:
        raise PolicyError("The folder is outside the permitted scan roots.")
    root = max(permitted, key=lambda r: len(r.parts))
    cursor = resolved
    while cursor != root and cursor != cursor.parent:
        if is_link(cursor):
            raise PolicyError("The folder path contains a symbolic link or junction.")
        cursor = cursor.parent
    if any(_inside(resolved, sys_root) for sys_root in system_roots()):
        raise PolicyError("System and application-data folders cannot be scanned.")
    lowered = [p.lower() for p in resolved.parts]
    if any(part in SYSTEM_PARTS for part in lowered):
        raise PolicyError("System and application-data folders cannot be scanned.")
    app = application_root.resolve()
    if _inside(resolved, app) or resolved == app:
        raise PolicyError("The application's own folders cannot be scanned.")
    return resolved
