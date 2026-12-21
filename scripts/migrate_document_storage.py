
from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from pathlib import Path, PurePosixPath

# Ensure the project root is importable when this script is run directly.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import select

from src.db.models import LoanDocument
from src.db.session import get_session_factory
from src.storage.backend import get_storage_backend


def sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0

    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)

    return digest.hexdigest(), size


def sha256_object(storage, key: str) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0

    with storage.get(key) as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)

    return digest.hexdigest(), size


def resolve_source(source_root: Path, storage_key: str) -> Path:
    # Storage keys must be relative POSIX paths.
    if "\\" in storage_key or "\x00" in storage_key:
        raise ValueError("Invalid storage key")

    key_path = PurePosixPath(storage_key)

    if key_path.is_absolute() or ".." in key_path.parts:
        raise ValueError("Unsafe storage key")

    source = source_root.joinpath(*key_path.parts).resolve()
    root = source_root.resolve()

    # Prevent paths or symlinks from escaping the source root.
    if not source.is_relative_to(root):
        raise ValueError("Source path escapes source root")

    return source


def migrate_document(document, source_root: Path, storage, apply: bool) -> dict:
    key = document.storage_key

    result = {
        "document_id": document.document_id,
        "storage_key": key,
        "status": "",
        "detail": "",
    }

    try:
        source = resolve_source(source_root, key)

        if not source.is_file():
            result["status"] = "SOURCE_MISSING"
            return result

        source_hash, source_size = sha256_file(source)

        if source_hash.lower() != document.sha256.lower():
            result["status"] = "SOURCE_HASH_MISMATCH"
            result["detail"] = "Source checksum differs from database"
            return result

        if source_size != document.size_bytes:
            result["status"] = "SOURCE_SIZE_MISMATCH"
            result["detail"] = "Source size differs from database"
            return result

        if storage.exists(key):
            target_hash, target_size = sha256_object(storage, key)

            if (
                target_hash.lower() == document.sha256.lower()
                and target_size == document.size_bytes
            ):
                result["status"] = "ALREADY_VERIFIED"
            else:
                result["status"] = "TARGET_CONFLICT"
                result["detail"] = (
                    "Destination exists but does not match expected content"
                )

            return result

        if not apply:
            result["status"] = "READY"
            result["detail"] = "Source verified; destination object missing"
            return result

        # Copy without changing the database record or original file.
        with source.open("rb") as stream:
            stored = storage.put(
                key,
                stream,
                content_type=document.content_type,
            )

        # Verify the backend's reported metadata.
        if (
            stored.sha256.lower() != document.sha256.lower()
            or stored.size_bytes != document.size_bytes
        ):
            storage.delete(key)
            result["status"] = "UPLOAD_METADATA_MISMATCH"
            result["detail"] = "Backend metadata did not match expected values"
            return result

        # Read back from the destination and verify actual stored bytes.
        target_hash, target_size = sha256_object(storage, key)

        if (
            target_hash.lower() != document.sha256.lower()
            or target_size != document.size_bytes
        ):
            storage.delete(key)
            result["status"] = "READBACK_VERIFICATION_FAILED"
            result["detail"] = "Read-back checksum or size mismatch"
            return result

        result["status"] = "COPIED_AND_VERIFIED"
        return result

    except Exception as exc:
        result["status"] = "ERROR"
        result["detail"] = f"{type(exc).__name__}: {exc}"
        return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Copy and verify legacy loan documents into configured storage."
    )
    parser.add_argument(
        "--source-root",
        required=True,
        help="Legacy document root, e.g. ./data/vault",
    )
    parser.add_argument(
        "--report",
        default="storage_migration_report.csv",
        help="CSV report path",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually copy missing objects. Without this, runs in dry-run mode.",
    )
    args = parser.parse_args()

    source_root = Path(args.source_root).resolve()

    if not source_root.is_dir():
        print(f"Source root does not exist: {source_root}")
        return 2

    storage = get_storage_backend()

    if not storage.health_check():
        print("Configured storage backend health check failed.")
        return 2

    session_factory = get_session_factory()
    session = session_factory()

    report_path = Path(args.report).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)

    counts: dict[str, int] = {}

    try:
        documents = session.execute(
            select(LoanDocument).order_by(LoanDocument.document_id)
        ).scalars()

        with report_path.open("w", newline="", encoding="utf-8") as report:
            writer = csv.DictWriter(
                report,
                fieldnames=[
                    "document_id",
                    "storage_key",
                    "status",
                    "detail",
                ],
            )
            writer.writeheader()

            for document in documents:
                result = migrate_document(
                    document,
                    source_root,
                    storage,
                    apply=args.apply,
                )

                writer.writerow(result)
                report.flush()

                status = result["status"]
                counts[status] = counts.get(status, 0) + 1

                print(
                    f"{document.document_id}: {status}"
                    + (f" - {result['detail']}" if result["detail"] else "")
                )

    finally:
        session.close()

    print("\nMigration summary")
    for status, count in sorted(counts.items()):
        print(f"  {status}: {count}")

    print(f"\nReport: {report_path}")

    failures = {
        "SOURCE_MISSING",
        "SOURCE_HASH_MISMATCH",
        "SOURCE_SIZE_MISMATCH",
        "TARGET_CONFLICT",
        "UPLOAD_METADATA_MISMATCH",
        "READBACK_VERIFICATION_FAILED",
        "ERROR",
    }

    if any(status in failures for status in counts):
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
