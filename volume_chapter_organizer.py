#!/usr/bin/env python3
"""
volume_chapter_organizer.py

Reorganizes manga folders that follow a "Vol. X Ch. Y" naming scheme:
chapters are renumbered sequentially starting at 1 within each volume, and
pages are moved/copied and renamed into one output folder per volume.
Volume pattern, chapter pattern, and series name are all passed on the
command line.

Runs in two phases so you get a chance to check the results before anything
is archived:
  Phase 1 (reorganize): chapters are renumbered sequentially per volume and
      pages are moved/copied + renamed into one output folder per volume.
  -- pauses here and shows you what changed --
  Phase 2 (archive): if --create-cbz was passed, each volume folder is
      packed into a .cbz.

Every move/copy/archive action is written to an undo log (JSON) as it
happens, so if something looks wrong you can revert the whole run with
--revert. This script never deletes your original page files outright
(--copy keeps them, and the default move just relocates them) so a revert
can always put moved files back -- unless you separately deleted something
yourself outside the script.

Example
-------
    python volume_chapter_organizer.py \
        --path "/manga/My Series" \
        --series "My Series" \
        --create-cbz

Undo the last run:
    python volume_chapter_organizer.py --revert "/manga/My Series/.volume_chapter_organizer_undo.json"
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import zipfile
from pathlib import Path

log = logging.getLogger("volume_chapter_organizer")

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
DEFAULT_LOG_NAME = ".volume_chapter_organizer_undo.json"


def natural_key(name: str):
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
                    log.info("Reverted move: %s -> %s", dst.name, src.name)
            elif op == "copy":
                dst = Path(entry["dst"])
                if dst.exists():
                    dst.unlink()
                    log.info("Removed copy: %s", dst.name)
            elif op == "mkdir":
                d = Path(entry["path"])
                if d.exists() and d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
                    log.info("Removed empty folder: %s", d.name)
            elif op == "create_cbz":
                cbz = Path(entry["path"])
                if cbz.exists():
                    cbz.unlink()
                    log.info("Removed archive: %s", cbz.name)
        except OSError as exc:
            log.error("Failed to revert entry %s: %s", entry, exc)
    log.info("Revert complete.")


def extract_vol_chapter(folder_name: str, vol_pattern: re.Pattern, ch_pattern: re.Pattern) -> tuple[str, int] | None:
    vol_match = vol_pattern.search(folder_name)
    ch_match = ch_pattern.search(folder_name)
    if not vol_match or not ch_match:
        return None
    return vol_match.group(1).zfill(2), int(ch_match.group(1))


def build_chapter_renumbering(base_path: Path, vol_pattern: re.Pattern, ch_pattern: re.Pattern) -> dict[str, dict[int, str]]:
    """Maps volume -> {old_chapter_int -> new sequential chapter string}."""
    volume_chapters: dict[str, list[int]] = {}
    for folder in base_path.iterdir():
        if not folder.is_dir():
            continue
        parsed = extract_vol_chapter(folder.name, vol_pattern, ch_pattern)
        if parsed is None:
            continue
        vol_num, ch_num = parsed
        volume_chapters.setdefault(vol_num, []).append(ch_num)

    mapping: dict[str, dict[int, str]] = {}
    for vol_num, chapters in volume_chapters.items():
        chapters.sort()
        mapping[vol_num] = {old_ch: str(i + 1).zfill(2) for i, old_ch in enumerate(chapters)}
    return mapping


def zip_folder(folder: Path, cbz_path: Path, run_log: RunLog) -> None:
    files = sorted((p for p in folder.rglob("*") if p.is_file()), key=lambda p: natural_key(p.name))
    try:
        with zipfile.ZipFile(cbz_path, "w", compression=zipfile.ZIP_STORED) as cbz:
            for file_path in files:
                cbz.write(file_path, file_path.relative_to(folder))
    except Exception:
        cbz_path.unlink(missing_ok=True)
        raise
    run_log.record(op="create_cbz", path=str(cbz_path))
    log.info("Created %s (%d pages)", cbz_path.name, len(files))


def confirm(prompt: str) -> bool:
    reply = input(f"{prompt} [y/N]: ").strip().lower()
    return reply in ("y", "yes")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Reorganize Vol./Ch. style manga folders into per-volume output folders.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--path", type=Path, help="Base directory containing chapter subfolders")
    parser.add_argument("--series", help='Series name for output naming, e.g. "We Won\'t Become Adults"')
    parser.add_argument("--vol-pattern", default=r"Vol\.\s*(\d+)", help="Regex with one capture group for the volume number")
    parser.add_argument("--ch-pattern", default=r"Ch\.\s*(\d+)", help="Regex with one capture group for the chapter number")
    parser.add_argument("--page-pattern", default=r"(\d+)", help="Regex with one capture group for the page number in filenames")
    parser.add_argument("--tag", default="(Scanlated) (Void)", help="Tag appended to output folder/file names")
    parser.add_argument("--copy", action="store_true", help="Copy files instead of moving them (uses more disk space, but originals stay untouched)")
    parser.add_argument("--create-cbz", action="store_true", help="Also pack each finished volume folder into a .cbz")
    parser.add_argument("--dry-run", action="store_true", help="Show what would happen without changing anything")
    parser.add_argument("--yes", "-y", action="store_true", help="Skip the confirmation prompt before archiving")
    parser.add_argument("--undo-log", type=Path, help="Where to write the undo log (default: <path>/.volume_chapter_organizer_undo.json)")
    parser.add_argument("--revert", type=Path, metavar="LOGFILE", help="Undo a previous run using its undo log, then exit")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.revert:
        revert_run(args.revert)
        return

    if not args.path or not args.series:
        parser.error("--path and --series are required (unless using --revert)")

    if not args.path.is_dir():
        log.error("Directory does not exist: %s", args.path)
        return

    vol_pattern = re.compile(args.vol_pattern)
    ch_pattern = re.compile(args.ch_pattern)
    page_pattern = re.compile(args.page_pattern)
    run_log = RunLog(args.undo_log or (args.path / DEFAULT_LOG_NAME), active=not args.dry_run)

    chapter_mapping = build_chapter_renumbering(args.path, vol_pattern, ch_pattern)
    if not chapter_mapping:
        log.warning("No folders matched --vol-pattern/--ch-pattern. Nothing to do.")
        return

    # Phase 1: reorganize (create volume folders, move/copy + rename pages into them).
    output_folders: dict[str, Path] = {}
    for vol_num in chapter_mapping:
        vol_folder_name = f"{args.series} v{vol_num} {args.tag}"
        vol_folder_path = args.path / vol_folder_name
        output_folders[vol_num] = vol_folder_path
        if not args.dry_run and not vol_folder_path.exists():
            vol_folder_path.mkdir(exist_ok=True)
            run_log.record(op="mkdir", path=str(vol_folder_path))

    input_folders = sorted((p for p in args.path.iterdir() if p.is_dir()), key=lambda p: natural_key(p.name))
    pages_moved = 0

    for folder in input_folders:
        if folder in output_folders.values():
            continue
        parsed = extract_vol_chapter(folder.name, vol_pattern, ch_pattern)
        if parsed is None:
            continue
        vol_num, old_ch_num = parsed
        new_ch_num = chapter_mapping[vol_num][old_ch_num]

        pages = sorted(
            (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS),
            key=lambda p: natural_key(p.name),
        )
        for page_path in pages:
            page_match = page_pattern.search(page_path.name)
            page_num = page_match.group(1).zfill(2) if page_match else None
            if page_num is None:
                log.warning("Could not parse page number from %s, skipping", page_path.name)
                continue
            new_filename = f"{args.series} v{vol_num} c{new_ch_num}-{page_num} {args.tag}{page_path.suffix.lower()}"
            dest = output_folders[vol_num] / new_filename
            try:
                if args.dry_run:
                    log.info("[dry-run] %s -> %s", page_path.name, dest.name)
                elif args.copy:
                    shutil.copy2(str(page_path), str(dest))
                    run_log.record(op="copy", src=str(page_path), dst=str(dest))
                else:
                    shutil.move(str(page_path), str(dest))
                    run_log.record(op="move", src=str(page_path), dst=str(dest))
                pages_moved += 1
            except OSError as exc:
                log.error("Failed to transfer %s: %s", page_path.name, exc)

        if not args.copy and not args.dry_run:
            try:
                if not any(folder.iterdir()):
                    folder.rmdir()
            except OSError as exc:
                log.error("Failed to remove empty folder %s: %s", folder.name, exc)

    run_log.save()

    if pages_moved == 0:
        log.info("No pages were processed. Nothing to do.")
        return

    verb = "Would reorganize" if args.dry_run else "Reorganized"
    log.info("\n%s %d page(s) into %d volume folder(s):", verb, pages_moved, len(output_folders))
    for vol_folder in output_folders.values():
        log.info("  %s", vol_folder.name)

    if args.dry_run:
        log.info("\n[dry-run] Nothing was actually changed, so there is nothing to archive yet.")
        return

    log.info("\nUndo log written to: %s", run_log.path)

    if not args.create_cbz:
        log.info("Done. (Pass --create-cbz to also pack volume folders into .cbz files.)")
        return

    # Phase 2: archive, only after confirmation.
    if not args.yes and not confirm("\nReorganizing done. Review the volume folders above, then archive into .cbz now?"):
        log.info(
            "Skipping archiving for now. Volume folders are left as-is.\n"
            "When you're ready, archive them with: python batch_cbz.py --path \"%s\"\n"
            "To undo the reorganizing instead, run: python volume_chapter_organizer.py --revert \"%s\"",
            args.path, run_log.path,
        )
        return

    for vol_folder in output_folders.values():
        cbz_path = args.path / f"{vol_folder.name}.cbz"
        try:
            zip_folder(vol_folder, cbz_path, run_log)
        except (OSError, zipfile.BadZipFile) as exc:
            log.error("Failed archiving %s: %s", vol_folder.name, exc)

    run_log.save()
    log.info("\nFile organization complete.")


if __name__ == "__main__":
    main()
