#!/usr/bin/env python3
"""
batch_cbz.py

Packs every subfolder of a base directory into a same-named .cbz file. No
renaming -- use manga_cbz_organizer.py first if folders/pages need
standardizing.

Notes on behavior:
  - Files are written into the zip in natural (numeric-aware) order instead
    of raw directory-listing order, so pages stay in reading order inside
    the archive.
  - --dry-run previews the run without touching anything.
  - --remove-source deletes the source folder once its .cbz exists.
  - Per-folder error handling logs and continues instead of stopping the
    whole batch.

Example
-------
    python batch_cbz.py --path "/manga/My Series"
"""
from __future__ import annotations

import argparse
import logging
import re
import shutil
import zipfile
from pathlib import Path

log = logging.getLogger("batch_cbz")


def natural_key(path: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", path.name)]


def create_cbz(folder: Path, cbz_path: Path, dry_run: bool) -> int:
    files = sorted((p for p in folder.rglob("*") if p.is_file()), key=natural_key)
    if dry_run:
        return len(files)

    try:
        with zipfile.ZipFile(cbz_path, "w", compression=zipfile.ZIP_STORED) as cbz:
            for file_path in files:
                cbz.write(file_path, file_path.relative_to(folder))
    except Exception:
        cbz_path.unlink(missing_ok=True)
        raise
    return len(files)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pack every subfolder of a directory into a same-named .cbz file.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--path", required=True, type=Path, help="Base directory containing folders to pack")
    parser.add_argument("--remove-source", action="store_true", help="Delete each source folder after its .cbz is created")
    parser.add_argument("--dry-run", action="store_true", help="Show what would happen without writing any files")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if not args.path.is_dir():
        log.error("Directory does not exist: %s", args.path)
        return

    folders = sorted((p for p in args.path.iterdir() if p.is_dir()), key=natural_key)

    created = 0
    for folder in folders:
        cbz_path = args.path / f"{folder.name}.cbz"
        if cbz_path.exists():
            log.info("Skipping %s, %s already exists", folder.name, cbz_path.name)
            continue
        try:
            count = create_cbz(folder, cbz_path, args.dry_run)
            verb = "Would create" if args.dry_run else "Created"
            log.info("%s %s (%d file(s))", verb, cbz_path.name, count)
            created += 1
            if args.remove_source and not args.dry_run:
                shutil.rmtree(folder)
                log.info("Removed source folder %s", folder.name)
        except (OSError, zipfile.BadZipFile) as exc:
            log.error("Error creating CBZ for %s: %s", folder.name, exc)

    log.info("CBZ creation process completed. %d archive(s) created.", created)


if __name__ == "__main__":
    main()
