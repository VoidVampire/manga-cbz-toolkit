#!/usr/bin/env python3
r"""
manga_cbz_organizer.py

Renames manga chapter folders and their page images to a standard scanlation
naming scheme, then packs each chapter into a .cbz archive. The series name
and the regexes used to detect chapter/page numbers are passed on the
command line, so one script covers any series without editing source code.

Runs in two phases so you get a chance to check the results before anything
is archived:
  Phase 1 (rename): matching chapter folders and their page images are
      renamed to the standard scanlation naming scheme.
  -- pauses here and shows you what changed --
  Phase 2 (archive): each renamed folder is packed into a .cbz.

Every rename/archive action is written to an undo log (JSON) as it happens,
so if something looks wrong you can revert the whole run with --revert.
Note: --remove-source deletions can never be undone (the files are gone) --
the revert step will tell you this rather than pretend otherwise.

Examples
--------
Chapters named "Chapter 15", "Chapter 15.5", with no "c" prefix in the output:
    python manga_cbz_organizer.py \
        --path "/manga/My Series" \
        --series "My Series" \
        --chapter-pattern "Chapter (\d+(?:\.\d*[1-9])?)" \
        --chapter-prefix ""

Preview without touching anything:
    python manga_cbz_organizer.py --path ... --series ... --chapter-pattern ... --dry-run

Skip the confirmation prompt (e.g. for automation):
    python manga_cbz_organizer.py --path ... --series ... --chapter-pattern ... --yes

Undo the last run:
    python manga_cbz_organizer.py --revert "/manga/My Series/.manga_cbz_organizer_undo.json"
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import zipfile
from pathlib import Path

log = logging.getLogger("manga_cbz_organizer")

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
DEFAULT_LOG_NAME = ".manga_cbz_organizer_undo.json"


def pad_number(num: str, length: int) -> str:
    """Zero-pad the integer part of a number string; keeps decimals intact
    (e.g. "15.5" -> "015.5", "7" -> "007")."""
    if "." in num:
        integer_part, decimal_part = num.split(".", 1)
        return f"{str(int(integer_part)).zfill(length)}.{decimal_part}"
    return str(int(num)).zfill(length)


def natural_key(name: str):
    """Sort key that treats embedded digit runs numerically, so page 2
    sorts before page 10."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


class RunLog:
    """Records every filesystem change made this run so it can be reverted."""

    def __init__(self, path: Path, active: bool):
        self.path = path
        self.active = active
        self.entries: list[dict] = []

    def record(self, **entry) -> None:
        if self.active:
            self.entries.append(entry)

    def save(self) -> None:
        if self.active and self.entries:
            self.path.write_text(json.dumps(self.entries, indent=2))


def revert_run(log_path: Path) -> None:
    if not log_path.exists():
        log.error("Undo log not found: %s", log_path)
        return
    entries = json.loads(log_path.read_text())
    for entry in reversed(entries):
        op = entry.get("op")
        try:
            if op == "move":
                src, dst = Path(entry["src"]), Path(entry["dst"])
                if dst.exists():
                    src.parent.mkdir(parents=True, exist_ok=True)
                    dst.rename(src)
                    log.info("Reverted: %s -> %s", dst.name, src.name)
            elif op == "create_cbz":
                cbz = Path(entry["path"])
                if cbz.exists():
                    cbz.unlink()
                    log.info("Removed archive: %s", cbz.name)
            elif op == "remove_source":
                log.warning(
                    "Cannot restore %s -- it was permanently deleted (--remove-source). "
                    "No filesystem action can bring this back.",
                    entry["path"],
                )
        except OSError as exc:
            log.error("Failed to revert entry %s: %s", entry, exc)
    log.info("Revert complete. (Deleted source folders, if any, could not be restored.)")


def find_image_number(filename: str, image_pattern: re.Pattern) -> str | None:
    match = image_pattern.search(filename)
    return match.group(1) if match else None


def rename_chapter_folder(
    folder: Path,
    chapter_num_raw: str,
    args: argparse.Namespace,
    image_pattern: re.Pattern,
    run_log: RunLog,
) -> tuple[Path, str] | None:
    """Phase 1: rename the folder and its images. Returns (new_folder_path, chapter_padded)."""
    chapter_padded = pad_number(chapter_num_raw, args.chapter_pad_length)
    new_folder_name = f"{args.series} {args.chapter_prefix}{chapter_padded} {args.tag}"
    new_folder_path = folder.with_name(new_folder_name)

    if args.dry_run:
        log.info("[dry-run] folder: %s -> %s", folder.name, new_folder_name)
        return folder, chapter_padded

    if new_folder_path != folder:
        folder.rename(new_folder_path)
        run_log.record(op="move", src=str(folder), dst=str(new_folder_path))

    images = sorted(new_folder_path.iterdir(), key=lambda p: natural_key(p.name))
    for image_path in images:
        if not image_path.is_file() or image_path.suffix.lower() not in IMAGE_EXTS:
            continue
        page_num = find_image_number(image_path.name, image_pattern)
        if page_num is None:
            log.warning("Could not parse page number from %s, skipping rename", image_path.name)
            continue
        page_padded = pad_number(page_num, args.page_pad_length)
        new_image_name = (
            f"{args.series} {args.chapter_prefix}{chapter_padded} - "
            f"{page_padded} {args.tag}{image_path.suffix.lower()}"
        )
        new_image_path = image_path.with_name(new_image_name)
        if new_image_path != image_path:
            image_path.rename(new_image_path)
            run_log.record(op="move", src=str(image_path), dst=str(new_image_path))

    return new_folder_path, chapter_padded


def archive_chapter_folder(
    folder: Path,
    chapter_padded: str,
    args: argparse.Namespace,
    run_log: RunLog,
) -> None:
    """Phase 2: zip the (already renamed) folder into a .cbz, optionally remove the source."""
    cbz_name = f"{args.series} {args.chapter_prefix}{chapter_padded} {args.tag}.cbz"
    cbz_path = folder.parent / cbz_name

    if args.dry_run:
        log.info("[dry-run] Would create %s", cbz_name)
        return

    files = sorted((p for p in folder.rglob("*") if p.is_file()), key=lambda p: natural_key(p.name))
    try:
        with zipfile.ZipFile(cbz_path, "w", compression=zipfile.ZIP_STORED) as cbz:
            for file_path in files:
                cbz.write(file_path, file_path.relative_to(folder))
    except Exception:
        cbz_path.unlink(missing_ok=True)
        raise
    run_log.record(op="create_cbz", path=str(cbz_path))
    log.info("Created %s (%d pages)", cbz_name, len(files))

    if args.remove_source:
        run_log.record(op="remove_source", path=str(folder))
        for f in sorted(folder.rglob("*"), reverse=True):
            f.unlink() if f.is_file() else f.rmdir()
        folder.rmdir()
        log.info("Removed source folder %s", folder.name)


def confirm(prompt: str) -> bool:
    reply = input(f"{prompt} [y/N]: ").strip().lower()
    return reply in ("y", "yes")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Rename manga chapter folders/pages, then (after confirmation) pack them into .cbz files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--path", type=Path, help="Base directory containing chapter subfolders")
    parser.add_argument("--series", help='Series name, e.g. "Soul Land V"')
    parser.add_argument("--chapter-pattern", help=r'Regex with one capture group for the chapter number, e.g. "Chapter (\d+(?:\.\d*[1-9])?)"')
    parser.add_argument(
        "--image-pattern",
        default=r"(\d+)\.(jpg|jpeg|png|webp)",
        help="Regex with one capture group for the page number (default matches trailing digits before the extension)",
    )
    parser.add_argument("--chapter-prefix", default="c", help='Prefix before the chapter number, e.g. "c" -> "c015". Pass "" for none.')
    parser.add_argument("--chapter-pad-length", type=int, default=3, help="Zero-pad width for chapter numbers (default 3)")
    parser.add_argument("--page-pad-length", type=int, default=2, help="Zero-pad width for page numbers (default 2)")
    parser.add_argument("--tag", default="(Scanlated) (Void)", help="Tag appended to folder/file/cbz names")
    parser.add_argument("--remove-source", action="store_true", help="Delete the source folder after the .cbz is created (cannot be reverted)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would happen without changing anything")
    parser.add_argument("--yes", "-y", action="store_true", help="Skip the confirmation prompt before archiving")
    parser.add_argument("--undo-log", type=Path, help="Where to write the undo log (default: <path>/.manga_cbz_organizer_undo.json)")
    parser.add_argument("--revert", type=Path, metavar="LOGFILE", help="Undo a previous run using its undo log, then exit")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.revert:
        revert_run(args.revert)
        return

    if not args.path or not args.series or not args.chapter_pattern:
        parser.error("--path, --series and --chapter-pattern are required (unless using --revert)")

    if not args.path.is_dir():
        log.error("Directory does not exist: %s", args.path)
        return

    chapter_pattern = re.compile(args.chapter_pattern)
    image_pattern = re.compile(args.image_pattern, re.IGNORECASE)
    run_log = RunLog(args.undo_log or (args.path / DEFAULT_LOG_NAME), active=not args.dry_run)

    folders = sorted((p for p in args.path.iterdir() if p.is_dir()), key=lambda p: natural_key(p.name))

    # Phase 1: rename.
    renamed: list[tuple[Path, str]] = []
    for folder in folders:
        match = chapter_pattern.search(folder.name)
        if not match:
            continue
        try:
            result = rename_chapter_folder(folder, match.group(1), args, image_pattern, run_log)
            if result:
                renamed.append(result)
        except OSError as exc:
            log.error("Failed renaming %s: %s", folder.name, exc)

    run_log.save()

    if not renamed:
        log.info("No folders matched --chapter-pattern. Nothing to do.")
        return

    verb = "Would rename" if args.dry_run else "Renamed"
    log.info("\n%s %d chapter folder(s):", verb, len(renamed))
    for folder, _ in renamed:
        log.info("  %s", folder.name)

    if args.dry_run:
        log.info("\n[dry-run] Nothing was actually changed, so there is nothing to archive yet.")
        return

    log.info("\nUndo log written to: %s", run_log.path)

    # Phase 2: archive, only after confirmation.
    if not args.yes and not confirm("\nRenaming done. Review the files above, then archive into .cbz now?"):
        log.info(
            "Skipping archiving for now. Renamed folders are left as-is.\n"
            "When you're ready, archive them with: python batch_cbz.py --path \"%s\"\n"
            "To undo the renaming instead, run: python manga_cbz_organizer.py --revert \"%s\"",
            args.path, run_log.path,
        )
        return

    for folder, chapter_padded in renamed:
        try:
            archive_chapter_folder(folder, chapter_padded, args, run_log)
        except (OSError, zipfile.BadZipFile) as exc:
            log.error("Failed archiving %s: %s", folder.name, exc)

    run_log.save()
    log.info("\nDone. Processed %d chapter folder(s).", len(renamed))


if __name__ == "__main__":
    main()
