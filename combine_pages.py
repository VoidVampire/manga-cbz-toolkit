#!/usr/bin/env python3
"""
combine_pages.py

Combines manga pages pairwise into two-page spreads using ImageMagick's
`magick` command (via subprocess), while leaving a configurable number of
leading and trailing pages untouched.

  - Walks the input directory tree, mirroring structure into the output dir.
  - Keeps the first N pages and last M pages as-is (--start-copy / --end-copy).
  - Combines the remaining "middle" pages two at a time, left-to-right,
    via `magick img1 img2 +append output`.
  - If the middle pages don't pair up evenly, the odd one out is dropped
    (intentional: it means a spread boundary doesn't line up as expected,
    and it's simpler to flag by omission than guess).
  - Files are sorted with a plain lexicographic sort, so filenames should
    already be zero-padded (e.g. "001.jpg", "002.jpg") for correct ordering.

On top of the core logic:
  - Checks that `magick` is on PATH before doing anything, and fails
    immediately with a clear message if it isn't.
  - Checks each `magick` call's exit code and logs stderr on failure
    instead of ignoring it.
  - CLI arguments instead of a hardcoded path, plus --dry-run.

Example
-------
    python combine_pages.py \
        --input "/manga/My Series" \
        --output "/manga/My Series - combined" \
        --start-copy 1 --end-copy 3
"""
from __future__ import annotations

import argparse
import glob
import logging
import os
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger("combine_pages")

IMAGE_EXTENSIONS = ["*.jpg", "*.jpeg", "*.png", "*.gif", "*.bmp", "*.tiff"]


def run_magick_append(img1: str, img2: str, output_img: str, dry_run: bool) -> bool:
    """Combine two images side by side via `magick img1 img2 +append output`.
    Returns True on success."""
    if dry_run:
        log.info("[dry-run] magick %s %s +append %s", img1, img2, output_img)
        return True

    try:
        result = subprocess.run(
            ["magick", img1, img2, "+append", output_img],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except FileNotFoundError:
        log.error("`magick` was not found while running -- is ImageMagick still installed and on PATH?")
        return False

    if result.returncode != 0:
        log.error("magick failed combining %s + %s: %s", img1, img2, result.stderr.strip())
        return False
    return True


def safe_copy(src: str, dst: str, dry_run: bool) -> bool:
    if dry_run:
        log.info("[dry-run] copy %s -> %s", src, dst)
        return True
    try:
        shutil.copy(src, dst)
        return True
    except OSError as exc:
        log.error("Failed to copy %s -> %s: %s", src, dst, exc)
        return False


def process_images(input_dir: str, output_dir: str, start_copy: int, end_copy: int, dry_run: bool) -> dict:
    stats = {"copied": 0, "combined": 0, "skipped_folders": 0, "failed": 0}

    for root, _dirs, _files in os.walk(input_dir):
        relative_path = os.path.relpath(root, input_dir)
        output_subdir = os.path.normpath(os.path.join(output_dir, relative_path))
        if not dry_run:
            os.makedirs(output_subdir, exist_ok=True)

        image_files = []
        for ext in IMAGE_EXTENSIONS:
            image_files.extend(glob.glob(os.path.join(root, ext)))
        image_files.sort()

        if len(image_files) < (start_copy + end_copy + 2):
            if image_files:
                log.warning("Not enough images in folder: %s", root)
                stats["skipped_folders"] += 1
            continue

        count = 1

        # Copy start images.
        for i in range(start_copy):
            if i >= len(image_files):
                break
            img = image_files[i]
            ext = os.path.splitext(img)[1]
            dest = os.path.join(output_subdir, f"{str(count).zfill(3)}{ext}")
            if safe_copy(img, dest, dry_run):
                stats["copied"] += 1
            else:
                stats["failed"] += 1
            count += 1

        # Combine middle images two at a time (an unpaired leftover is intentionally dropped).
        middle_images = image_files[start_copy: len(image_files) - end_copy]
        for i in range(0, len(middle_images), 2):
            if i + 1 >= len(middle_images):
                break
            img1 = middle_images[i]
            img2 = middle_images[i + 1]
            output_img = os.path.join(output_subdir, f"{str(count).zfill(3)}{os.path.splitext(img1)[1]}")
            if run_magick_append(img1, img2, output_img, dry_run):
                stats["combined"] += 1
            else:
                stats["failed"] += 1
            count += 1

        # Copy end images.
        for i in range(end_copy):
            idx = len(image_files) - end_copy + i
            if idx < 0 or idx >= len(image_files):
                continue
            img = image_files[idx]
            ext = os.path.splitext(img)[1]
            dest = os.path.join(output_subdir, f"{str(count).zfill(3)}{ext}")
            if safe_copy(img, dest, dry_run):
                stats["copied"] += 1
            else:
                stats["failed"] += 1
            count += 1

    return stats


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combine manga pages pairwise into spreads via ImageMagick, keeping N start/end pages untouched.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--input", required=True, type=Path, help="Input directory")
    parser.add_argument("--output", required=True, type=Path, help="Output directory")
    parser.add_argument("--start-copy", type=int, default=1, help="Number of leading pages to copy unchanged (default 1)")
    parser.add_argument("--end-copy", type=int, default=1, help="Number of trailing pages to copy unchanged (default 1)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would happen without writing/running anything")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if not args.input.is_dir():
        log.error("Input directory does not exist: %s", args.input)
        return

    if not args.dry_run and shutil.which("magick") is None:
        log.error(
            "`magick` was not found on PATH. Install ImageMagick and make sure the `magick` "
            "command is available before running this script."
        )
        return

    stats = process_images(str(args.input), str(args.output), args.start_copy, args.end_copy, args.dry_run)

    log.info(
        "Done. Copied %d page(s), combined %d spread(s), %d failure(s), %d folder(s) skipped (too few images).",
        stats["copied"], stats["combined"], stats["failed"], stats["skipped_folders"],
    )


if __name__ == "__main__":
    main()
