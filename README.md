# manga-cbz-toolkit

Command-line tools for organizing manga chapter/volume folders into properly
named, standardized `.cbz` archives — plus a page-combining tool for
building two-page spreads.

Four independent scripts, each usable on its own:

| Script                                                       | Purpose                                                                                                                 |
| ------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------- |
| [`manga_cbz_organizer.py`](#manga_cbz_organizerpy)           | Rename chapter folders/pages to a standard scanlation naming scheme, then archive each chapter as a `.cbz`              |
| [`volume_chapter_organizer.py`](#volume_chapter_organizerpy) | Reorganize `Vol. X Ch. Y` style folders into per-volume folders with renumbered chapters, optionally archived as `.cbz` |
| [`combine_pages.py`](#combine_pagespy)                       | Combine manga pages pairwise into two-page spreads via ImageMagick                                                      |
| [`batch_cbz.py`](#batch_cbzpy)                               | Archive every subfolder of a directory into a same-named `.cbz`, no renaming                                            |

All scripts are pure standard library except `combine_pages.py`, which
shells out to ImageMagick's `magick` command.

## Requirements

- Python 3.10+
- [ImageMagick](https://imagemagick.org/script/download.php) with the
  `magick` command on your `PATH` — **only needed for `combine_pages.py`**

No pip packages are required.

## Install

```bash
git clone https://github.com/<you>/manga-cbz-toolkit.git
cd manga-cbz-toolkit
```

Nothing to build — just run the scripts with `python3`.

## Common concepts across scripts

- **`--dry-run`**: preview exactly what would happen — every rename, move,
  copy, and archive — without touching a single file. Always run this first
  on a folder you haven't organized before.
- **Confirmation before archiving**: `manga_cbz_organizer.py` and
  `volume_chapter_organizer.py` rename/reorganize first, show you the
  result, and pause before creating any `.cbz` files. Answer no and you can
  inspect everything with renaming already done but nothing archived yet.
  Pass `--yes` / `-y` to skip the prompt for scripted or repeat runs.
- **Undo log + `--revert`**: the same two scripts write a JSON log of every
  filesystem change they make (default: a hidden file dropped into
  `--path`). If a run goes wrong, re-run the script with
  `--revert <path-to-log>` to undo it — folders/files renamed back,
  created `.cbz` files removed. The one thing that _can't_ be undone is
  `--remove-source` (it deletes the original folder outright); the revert
  step will tell you plainly if it hit one of these instead of pretending
  to fix it.
- **`.cbz` archives are uncompressed** (`ZIP_STORED`), since manga pages are
  already compressed images — this is standard practice for comic archives
  and avoids wasted CPU time for no space savings.
- Filenames are read in **natural order** (`2.jpg` before `10.jpg`), not
  plain alphabetical, wherever it matters for output ordering.

## `manga_cbz_organizer.py`

Renames matching chapter folders and their page images to
`SeriesName cXXX (Scanlated) (Void)` (and pages to
`SeriesName cXXX - XX (Scanlated) (Void).ext`), then packs each into a
`.cbz`. You provide the series name and a regex for extracting the chapter
number — one script covers any series.

```bash
python manga_cbz_organizer.py \
  --path "/manga/My Series" \
  --series "My Series" \
  --chapter-pattern "Chapter (\d+(?:\.\d*[1-9])?)"
```

Chapters like `Chapter 15` or `Chapter 15.5` are detected and zero-padded
automatically (`c015`, `c015.5`).

Useful flags:

- `--chapter-prefix ""` — drop the `c` prefix if your series doesn't use one
- `--chapter-pad-length` / `--page-pad-length` — control zero-padding width
- `--tag` — change the `(Scanlated) (Void)` suffix
- `--remove-source` — delete the source folder once its `.cbz` exists
  (cannot be reverted)
- `--dry-run`, `--yes`, `--revert`

## `volume_chapter_organizer.py`

For series organized as `Vol. X Ch. Y` folders. Renumbers chapters
sequentially starting at 1 within each volume, and moves (or copies) pages
into one output folder per volume with standardized names.

```bash
python volume_chapter_organizer.py \
  --path "/manga/My Series" \
  --series "My Series" \
  --create-cbz
```

Useful flags:

- `--vol-pattern` / `--ch-pattern` / `--page-pattern` — customize the
  regexes used to detect volume, chapter, and page numbers
- `--copy` — copy pages instead of moving them (uses more disk space, but
  originals are left untouched)
- `--create-cbz` — also pack each finished volume folder into a `.cbz`
- `--dry-run`, `--yes`, `--revert`

## `combine_pages.py`

Walks a folder of manga pages and combines the middle pages pairwise into
side-by-side spreads via `magick img1 img2 +append output`, keeping a
configurable number of leading/trailing pages untouched.

```bash
python combine_pages.py \
  --input "/manga/My Series" \
  --output "/manga/My Series - combined" \
  --start-copy 1 --end-copy 3
```

Notes:

- Requires `magick` on `PATH`; the script checks this upfront (except in
  `--dry-run`, which never calls it) and fails with a clear message if it's
  missing.
- If the middle pages don't pair up evenly, the leftover odd page is
  dropped rather than guessed at.
- Filenames are sorted with a plain alphabetical sort, so make sure pages
  are already zero-padded (running `manga_cbz_organizer.py` or
  `volume_chapter_organizer.py` first takes care of that).

## `batch_cbz.py`

The simplest tool: archives every subfolder of a directory into a
same-named `.cbz`, with no renaming. Use this after `combine_pages.py`, or
any time you just need folders zipped up.

```bash
python batch_cbz.py --path "/manga/My Series"
```

Useful flags:

- `--remove-source` — delete each source folder once its `.cbz` exists
- `--dry-run`

## Typical workflows

Standard chapter-per-folder series:

```bash
python manga_cbz_organizer.py --path "/manga/My Series" --series "My Series" \
  --chapter-pattern "Chapter (\d+)" --dry-run   # preview first
python manga_cbz_organizer.py --path "/manga/My Series" --series "My Series" \
  --chapter-pattern "Chapter (\d+)"             # then run for real
```

Volume-organized series, with spreads combined first:

```bash
python combine_pages.py --input "/manga/My Series" --output "/manga/My Series - combined"
python volume_chapter_organizer.py --path "/manga/My Series - combined" \
  --series "My Series" --create-cbz
```

Just archive a folder of pre-organized chapter folders:

```bash
python batch_cbz.py --path "/manga/My Series"
```
