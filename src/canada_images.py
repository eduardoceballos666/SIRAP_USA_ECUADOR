"""Sort and load the Canadian photographs kept in Drive.

The photographs are supplied by the operator and are not part of this repository (their licences are not
verified). They live in Drive under ``datasets/canada`` in two folders: ``whole_scenes`` (a vehicle or street with
the plate somewhere in the frame, the input of the detector) and ``cropped_plates`` (the plate alone, the input of
OCR experiments). ``datasets/canada/image_kinds.csv`` records which kind each file is, so the notebook can put a
loose file into the right folder and load each folder on its own.
"""
from __future__ import annotations

import csv
import shutil
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

SCENE, CROP = "whole_scene", "cropped_plate"
KIND_FOLDERS = {SCENE: "whole_scenes", CROP: "cropped_plates"}
IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp"})
DEFAULT_KINDS_CSV = Path(__file__).resolve().parents[1] / "datasets/canada/image_kinds.csv"


def _key(name: str) -> str:
    # Drive and the zip files may spell the same name with different Unicode forms or letter case.
    return unicodedata.normalize("NFC", name).casefold()


def _is_image(path: Path) -> bool:
    return path.is_file() and not path.name.startswith(".") and path.suffix.lower() in IMAGE_SUFFIXES


def load_image_kinds(csv_path: Path | str = DEFAULT_KINDS_CSV) -> dict[str, str]:
    """Read ``file,kind`` rows into ``{normalised file name: kind}``; reject unknown kinds and repeated names."""
    kinds: dict[str, str] = {}
    with open(csv_path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != ["file", "kind"]:
            raise ValueError(f"{csv_path}: expected the columns file,kind, found {reader.fieldnames}")
        for row_number, row in enumerate(reader, start=2):
            name, kind = (row["file"] or "").strip(), (row["kind"] or "").strip()
            if not name or "/" in name or "\\" in name:
                raise ValueError(f"{csv_path}:{row_number}: '{name}' is not a plain file name")
            if kind not in KIND_FOLDERS:
                raise ValueError(f"{csv_path}:{row_number}: kind '{kind}' must be one of {sorted(KIND_FOLDERS)}")
            if _key(name) in kinds:
                raise ValueError(f"{csv_path}:{row_number}: '{name}' is listed twice")
            kinds[_key(name)] = kind
    return kinds


@dataclass
class SortReport:
    moved: list[tuple[str, str]] = field(default_factory=list)  # (file name, kind)
    would_move: list[tuple[str, str]] = field(default_factory=list)
    unclassified: list[str] = field(default_factory=list)  # images in the folder that image_kinds.csv does not list
    conflicts: list[str] = field(default_factory=list)  # a different file with that name is already in the target folder
    already_sorted: dict[str, int] = field(default_factory=dict)  # images found in each kind's folder
    missing: list[str] = field(default_factory=list)  # listed in the CSV, found nowhere

    def summary(self) -> str:
        lines = [f"moved {len(self.moved)}, would move {len(self.would_move)}"]
        lines += [f"{folder}: {count} image(s) in place" for folder, count in self.already_sorted.items()]
        if self.unclassified:
            lines.append(f"not in image_kinds.csv, left where they are ({len(self.unclassified)}): {', '.join(self.unclassified[:5])}"
                         + (" ..." if len(self.unclassified) > 5 else ""))
        if self.conflicts:
            lines.append(f"name already used in the target folder, left where they are ({len(self.conflicts)}): {', '.join(self.conflicts[:5])}")
        if self.missing:
            lines.append(f"listed in image_kinds.csv but not found ({len(self.missing)})")
        return "\n".join(lines)


def sort_images(root: Path | str, kinds: dict[str, str], *, scenes_dir: Path | str | None = None,
                crops_dir: Path | str | None = None, dry_run: bool = False) -> SortReport:
    """Move the loose images directly inside ``root`` into the folder of their kind.

    Nothing is overwritten, deleted or renamed; an image that the table does not list stays where it is.
    Running it again after everything is sorted changes nothing.
    """
    root = Path(root)
    targets = {SCENE: Path(scenes_dir) if scenes_dir else root / KIND_FOLDERS[SCENE],
               CROP: Path(crops_dir) if crops_dir else root / KIND_FOLDERS[CROP]}
    report = SortReport()
    seen: set[str] = set()
    for kind, folder in targets.items():
        if folder.is_dir():
            in_place = [path for path in folder.iterdir() if _is_image(path)]
            report.already_sorted[folder.name] = len(in_place)
            seen.update(_key(path.name) for path in in_place)
    loose = sorted((path for path in root.iterdir() if _is_image(path)), key=lambda path: path.name.lower()) if root.is_dir() else []
    for path in loose:
        kind = kinds.get(_key(path.name))
        if kind is None:
            report.unclassified.append(path.name)
            continue
        seen.add(_key(path.name))
        target = targets[kind] / path.name
        if target.exists():
            report.conflicts.append(path.name)
        elif dry_run:
            report.would_move.append((path.name, kind))
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(target))
            report.moved.append((path.name, kind))
    report.missing = sorted(key for key in kinds if key not in seen)
    return report


def list_images(folder: Path | str) -> list[Path]:
    """The images directly inside ``folder``, in name order; an absent folder has none."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted((path for path in folder.iterdir() if _is_image(path)), key=lambda path: path.name.lower())


def describe_images(folder: Path | str) -> list[dict]:
    """One row per image: file, width, height, size_kb and whether Pillow can read it all (``readable``)."""
    rows = []
    for path in list_images(folder):
        row = {"file": path.name, "width": None, "height": None, "size_kb": round(path.stat().st_size / 1024, 1), "readable": False}
        try:
            with Image.open(path) as image:
                row["width"], row["height"] = image.size
                image.load()
            row["readable"] = True
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
        rows.append(row)
    return rows
