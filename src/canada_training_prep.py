"""Checks and helpers that make the Canada notebook safe to run in Colab (sections 4.2 to 4.4 and 19.1).

Training needs a box on every plate and some reviewed scenes without a plate; the OCR is measured against plate
text and provinces that a person typed. These functions read the two tables kept in Drive, say exactly what is
missing and never turn an unlabelled image into a label: a placeholder stays a placeholder until someone, or a
model whose boxes the person accepted, fills it.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import shutil
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from src.canada_images import list_images
from src.canada_jurisdiction import ABBREVIATIONS, PRINTED_NAMES, _letters
from src.countries import CANADA_JURISDICTIONS

PLACEHOLDER = "TODO"
SPLITS = ("train", "valid", "test")
SCENE_COLUMNS = ("image_file", "split", "source_group", "x", "y", "width", "height")
CROP_COLUMNS = ("image_file", "serial_gt", "jurisdiction_gt", "legible", "notes")
BOX = ("x", "y", "width", "height")
MINIMUM_IMAGES = {"train": 10, "valid": 3}  # a floor against a lopsided table, not a sample-size target
MINIMUM_NEGATIVES = {"train": 1, "valid": 1}  # the notebook's own rule for training
NEGATIVE_FOLDER = "synthetic_negatives"
NEGATIVE_SUFFIX = "__noplate"


def _read_rows(path: Path, columns: tuple[str, ...]) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = [column for column in columns if column not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path.name}: missing column(s) {', '.join(missing)}")
        return [{key: (value or "").strip() for key, value in row.items() if key} for row in reader]


def _split_name(value: str) -> str:
    value = value.strip().lower()
    return "valid" if value == "val" else value


# ----------------------------------------------------------------------------------------------- scene boxes
NOT_IN_SCENES_FOLDER = "is listed but is not in the scenes folder"
CANNOT_OPEN = "cannot be opened as an image"
# Many web photos are WEBP whatever their extension. A Python session that loaded one Pillow and then had another
# installed over it (Colab, section 1) reads JPEG and PNG but no longer WEBP, so say that instead of "broken file".
WEBP_HINT = ("{count} of them are WEBP photos (whatever their extension) and this Python session cannot read WEBP; in Colab "
             "that happens when Pillow is updated after it was loaded. Choose Runtime > Restart session, then Runtime > "
             "Run all. Do not delete these rows: they hold your plate boxes.")
DAMAGED_HINT = "Replace a damaged file in Drive with a good copy; do not delete its row."
# In Colab a photo can be missing for a moment: still loose in datasets/canada, or not shown yet by Drive. Deleting
# its row "fixes" the message but throws away a label that a person drew or typed, so the message says what to do.
KEEP_ROWS_HINT = ("Run section 4.1 again (it moves photos still loose in datasets/canada, and Drive can show files "
                  "late), then this cell. Do not delete these rows: they hold your {what}.")


def _same_name(name: str) -> str:
    # Drive, macOS and zip files may write the same accented name in two Unicode forms (é as one or two characters).
    return unicodedata.normalize("NFC", name)


def _is_webp(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            head = handle.read(12)
    except OSError:
        return False
    return head[:4] == b"RIFF" and head[8:12] == b"WEBP"


@dataclass
class SceneReport:
    rows: int = 0
    images: int = 0
    per_split: dict = field(default_factory=lambda: {split: dict(images=0, boxes=0, negatives=0) for split in SPLITS})
    unannotated: list = field(default_factory=list)  # images that still have a TODO placeholder
    missing: list = field(default_factory=list)  # images in the table that are not in the scenes folder
    blocking: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.blocking

    def summary(self) -> str:
        lines = [f"{self.images} image(s), {self.rows} row(s)"]
        lines += [f"  {split}: {s['images']} image(s), {s['boxes']} box(es), {s['negatives']} without a plate"
                  for split, s in self.per_split.items()]
        lines += [f"BLOCKING: {item}" for item in self.blocking] + [f"note: {item}" for item in self.warnings]
        return "\n".join(lines)


def check_scene_annotations(csv_path: Path | str, scenes_dir: Path | str) -> SceneReport:
    """Read the scene table the way the COCO converter does and list everything that would stop training."""
    csv_path, scenes_dir = Path(csv_path), Path(scenes_dir)
    report = SceneReport()
    if not csv_path.is_file():
        report.blocking.append(f"{csv_path.name} does not exist; run section 4.3 to create it")
        return report
    rows = _read_rows(csv_path, SCENE_COLUMNS)
    report.rows = len(rows)
    by_image: dict[str, list[dict]] = {}
    for row in rows:
        by_image.setdefault(row["image_file"], []).append(row)
    group_splits: dict[str, set] = {}
    problems: dict[str, list[str]] = {}
    rotated: list[str] = []
    same_file: dict[str, list[str]] = {}
    for image_file, image_rows in by_image.items():
        found = (scenes_dir / image_file)
        size = None
        if not found.is_file():
            problems.setdefault(NOT_IN_SCENES_FOLDER, []).append(image_file)
        else:
            try:
                with Image.open(found) as image:
                    size = image.size
                    if image.getexif().get(274, 1) != 1:
                        rotated.append(image_file)
                digest = hashlib.sha256(found.read_bytes()).hexdigest()
                same_file.setdefault(digest, []).append(image_file)
            except (OSError, ValueError):
                problems.setdefault(CANNOT_OPEN, []).append(image_file)
        splits = {_split_name(row["split"]) for row in image_rows}
        if len(splits) != 1 or next(iter(splits)) not in SPLITS:
            problems.setdefault("needs one split (train, valid or test)", []).append(image_file)
            continue
        split = next(iter(splits))
        groups = {row["source_group"] for row in image_rows}
        if "" in groups:
            problems.setdefault("has no source_group", []).append(image_file)
        for group in groups - {""}:
            group_splits.setdefault(group, set()).add(split)
        boxes, empty, placeholder = 0, 0, False
        for row in image_rows:
            values = [row[key] for key in BOX]
            if any(value.upper() == PLACEHOLDER for value in values):
                placeholder = True
            elif all(value == "" for value in values):
                empty += 1
            elif "" in values:
                problems.setdefault("has a box with a missing x, y, width or height", []).append(image_file)
            else:
                try:
                    x, y, width, height = map(float, values)
                except ValueError:
                    problems.setdefault("has coordinates that are not numbers", []).append(image_file)
                    continue
                if width <= 0 or height <= 0 or x < 0 or y < 0 or (size and (x + width > size[0] + 1 or y + height > size[1] + 1)):
                    problems.setdefault("has a box outside the image or with no area", []).append(image_file)
                else:
                    boxes += 1
        if placeholder:
            report.unannotated.append(image_file)
        elif boxes and empty:
            problems.setdefault("has both a box and an 'empty scene' row", []).append(image_file)
        else:
            report.images += 1
            stats = report.per_split[split]
            stats["images"] += 1
            stats["boxes"] += boxes
            stats["negatives"] += int(not boxes)
    report.images += len(report.unannotated)
    if report.unannotated:
        report.blocking.append(
            f"{len(report.unannotated)} scene(s) still have TODO instead of a plate box (draw it, or clear the four cells "
            "if the scene has no plate): " + ", ".join(sorted(report.unannotated)[:4]) + (" ..." if len(report.unannotated) > 4 else ""))
    report.missing = sorted(problems.get(NOT_IN_SCENES_FOLDER, []))
    for message, images in problems.items():
        text = f"{len(images)} scene(s) {message}: " + ", ".join(sorted(images)[:4]) + (" ..." if len(images) > 4 else "")
        if message == NOT_IN_SCENES_FOLDER:
            text += ". " + KEEP_ROWS_HINT.format(what="plate boxes")
        elif message == CANNOT_OPEN:
            webp = sum(_is_webp(scenes_dir / name) for name in images)
            text += ". " + (WEBP_HINT.format(count=webp) if webp else DAMAGED_HINT)
        report.blocking.append(text)
    split_of = {name: _split_name(rows_[0]["split"]) for name, rows_ in by_image.items()}
    twins = [names for names in same_file.values() if len({split_of.get(n) for n in names}) > 1]
    if twins:
        report.blocking.append("the same photograph is in more than one split: " + "; ".join(" = ".join(sorted(t)) for t in twins[:3]))
    if rotated:
        report.warnings.append(
            f"{len(rotated)} scene(s) carry an EXIF rotation ({', '.join(sorted(rotated)[:3])}). Training reads the stored pixels without "
            "rotating them, so draw those boxes on the stored orientation or rotate the file first")
    crossing = sorted(group for group, splits in group_splits.items() if len(splits) > 1)
    if crossing:
        report.blocking.append("source_group in more than one split (related photos must stay together): " + ", ".join(crossing[:4]))
    for split, minimum in MINIMUM_IMAGES.items():
        if report.per_split[split]["images"] < minimum:
            report.blocking.append(f"{split} has {report.per_split[split]['images']} annotated scene(s); at least {minimum} are needed")
    for split, minimum in MINIMUM_NEGATIVES.items():
        if report.per_split[split]["negatives"] < minimum:
            report.blocking.append(
                f"{split} has no scene without a plate: add real plate-free photos (clear the four box cells) or set "
                "ADD_PLATE_FREE_NEGATIVES = True to make synthetic ones")
    if report.per_split["test"]["images"] < 3:
        report.warnings.append(f"test has {report.per_split['test']['images']} scene(s); a final evaluation needs more")
    listed = {_same_name(Path(name).as_posix()) for name in by_image}
    unlisted = [path.name for path in list_images(scenes_dir) if _same_name(path.name) not in listed]
    if unlisted:
        report.warnings.append(f"{len(unlisted)} image(s) in the scenes folder are not in the table and are not used: " + ", ".join(unlisted[:4]))
    return report


# --------------------------------------------------------------------------------- boxes proposed by a detector
def propose_scene_boxes(detector, scenes_dir: Path | str, csv_path: Path | str, *, threshold: float = 0.5,
                        max_boxes: int = 3) -> dict[str, list[tuple]]:
    """Run ``detector`` on every scene that still has a TODO row; returns {image_file: [(x, y, w, h, confidence)]}.

    Pixels are those of the file as stored (no EXIF rotation), the same ones the COCO converter and the trainer use.
    Nothing is written. An image with no detection above the threshold is left out, never treated as empty.
    """
    scenes_dir = Path(scenes_dir)
    todo = sorted({row["image_file"] for row in _read_rows(Path(csv_path), SCENE_COLUMNS)
                   if any(row[key].upper() == PLACEHOLDER for key in BOX)})
    proposals: dict[str, list[tuple]] = {}
    for image_file in todo:
        path = scenes_dir / image_file
        if not path.is_file():
            continue
        with Image.open(path) as image:
            pixels = np.asarray(image.convert("RGB"))
        found = [d for d in detector.detect(pixels, max_detections=10) if d.confidence >= threshold]
        found.sort(key=lambda d: d.confidence, reverse=True)
        boxes = []
        for detection in found[:max_boxes]:
            x1, y1, x2, y2 = detection.box
            x1, y1 = max(0, math.floor(x1)), max(0, math.floor(y1))
            x2, y2 = min(pixels.shape[1], math.ceil(x2)), min(pixels.shape[0], math.ceil(y2))
            if x2 > x1 and y2 > y1:
                boxes.append((x1, y1, x2 - x1, y2 - y1, float(detection.confidence)))
        if boxes:
            proposals[image_file] = boxes
    return proposals


def accept_proposals(csv_path: Path | str, proposals: dict[str, list[tuple]]) -> dict[str, int]:
    """Write accepted boxes into the table, only over TODO rows. The original is kept once as ``*.before_proposals.csv``."""
    csv_path = Path(csv_path)
    rows = _read_rows(csv_path, SCENE_COLUMNS)
    with open(csv_path, newline="", encoding="utf-8-sig") as handle:
        fieldnames = list(csv.DictReader(handle).fieldnames)
    backup = csv_path.with_name(csv_path.stem + ".before_proposals.csv")
    if not backup.exists():
        shutil.copy2(csv_path, backup)
    out, filled, boxes = [], 0, 0
    for row in rows:
        is_todo = any(row[key].upper() == PLACEHOLDER for key in BOX)
        if is_todo and row["image_file"] in proposals:
            filled += 1
            for x, y, width, height, _ in proposals[row["image_file"]]:
                out.append({**row, "x": str(x), "y": str(y), "width": str(width), "height": str(height)})
                boxes += 1
        else:
            out.append(row)
    partial = csv_path.with_name(csv_path.name + ".partial")
    with open(partial, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(out)
    partial.replace(csv_path)
    return {"images_filled": filled, "boxes_written": boxes, "images_left_todo": sum(
        1 for row in out if any(row[key].upper() == PLACEHOLDER for key in BOX))}


# ---------------------------------------------------------------------------- synthetic plate-free scenes (opt in)
def _paint_over(pixels: np.ndarray, boxes: list[tuple[float, float, float, float]]) -> np.ndarray:
    """Fill the boxes (x, y, width, height), with a margin, from the surrounding pixels."""
    import cv2

    mask = np.zeros(pixels.shape[:2], np.uint8)
    for x, y, width, height in boxes:
        x, y, width, height = int(x), int(y), int(width), int(height)
        pad = max(2, int(.08 * max(width, height)))
        mask[max(0, y - pad):y + height + pad, max(0, x - pad):x + width + pad] = 255
    return cv2.inpaint(np.ascontiguousarray(pixels), mask, 5, cv2.INPAINT_TELEA)


def make_plate_free_scenes(csv_path: Path | str, scenes_dir: Path | str, *, wanted: dict[str, int] | None = None) -> list[str]:
    """Make sure each split has at least ``wanted[split]`` plate-free scenes, adding only the shortfall.

    Each new scene is an annotated one with its plate painted over, kept in the same split and group as its source.
    They are marked by the file name (``__noplate``) and live in ``synthetic_negatives/``; they are not independent
    photographs, so real plate-free scenes are better. Returns the file names written.
    """
    csv_path, scenes_dir = Path(csv_path), Path(scenes_dir)
    wanted = wanted or {"train": 2, "valid": 2}
    rows = _read_rows(csv_path, SCENE_COLUMNS)
    with open(csv_path, newline="", encoding="utf-8-sig") as handle:
        fieldnames = list(csv.DictReader(handle).fieldnames)
    have = {row["image_file"] for row in rows}
    positives: dict[str, list[dict]] = {}
    negatives = {split: 0 for split in SPLITS}
    for row in rows:
        if all(row[key].replace(".", "", 1).isdigit() for key in BOX):
            positives.setdefault(row["image_file"], []).append(row)
        elif all(row[key] == "" for key in BOX):
            negatives[_split_name(row["split"])] = negatives.get(_split_name(row["split"]), 0) + 1
    made: list[str] = []
    new_rows = []
    for split, minimum in wanted.items():
        count = minimum - negatives.get(split, 0)  # only the shortfall: real empty scenes already count
        for image_file in sorted(name for name, items in positives.items() if _split_name(items[0]["split"]) == split):
            if count <= 0:
                break
            target_name = f"{NEGATIVE_FOLDER}/{Path(image_file).stem}{NEGATIVE_SUFFIX}.jpg"
            if target_name in have:
                continue
            with Image.open(scenes_dir / image_file) as image:
                pixels = np.asarray(image.convert("RGB")).copy()
            pixels = _paint_over(pixels, [tuple(float(row[key]) for key in BOX) for row in positives[image_file]])
            target = scenes_dir / target_name
            target.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(pixels).save(target, quality=92)
            first = positives[image_file][0]
            new_rows.append({**{key: "" for key in fieldnames}, "image_file": target_name, "split": first["split"],
                             "source_group": first["source_group"]})
            made.append(target_name)
            count -= 1
    if new_rows:
        with open(csv_path, "a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
            writer.writerows(new_rows)
    return made


# ----------------------------------------------------------------------------------------- crop OCR references
_NAME_TO_CODE = {_letters(name): code for code, names in PRINTED_NAMES.items() for name in names}
_NAME_TO_CODE.update({_letters(name): code for code, name in CANADA_JURISDICTIONS.items()})
_NAME_TO_CODE.update({_letters(alias): code for alias, code in ABBREVIATIONS.items()})


def jurisdiction_code(text: str) -> str | None:
    """Province or territory code for a code, an English name or a French name (accents and punctuation ignored)."""
    return _NAME_TO_CODE.get(_letters(text or ""))


def load_crop_rgb(path: Path | str) -> np.ndarray:
    """A plate crop as an RGB array. Unlike the upload path of the app it accepts small crops (no 160 px floor)."""
    with Image.open(path) as image:
        return np.asarray(ImageOps.exif_transpose(image).convert("RGB"))


def normalise_serial(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


@dataclass
class CropReport:
    listed: int = 0
    scored: int = 0
    known_serials: int = 0
    known_jurisdictions: int = 0
    per_jurisdiction: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)  # crops in the table that are not in the crops folder
    problems: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return self.scored > 0 and not self.problems

    def summary(self) -> str:
        lines = [f"{self.listed} crop(s) listed, {self.scored} to score; plate text known for {self.known_serials}, "
                 f"province known for {self.known_jurisdictions}"]
        covered = {code: n for code, n in self.per_jurisdiction.items() if n}
        lines.append("provinces with at least one reference: " + (", ".join(f"{c} {n}" for c, n in sorted(covered.items())) or "none"))
        missing = sorted(set(CANADA_JURISDICTIONS) - set(covered))
        if missing:
            lines.append("provinces with no reference crop (their OCR cannot be measured): " + ", ".join(missing))
        lines += [f"to fix: {item}" for item in self.problems] + [f"note: {item}" for item in self.warnings]
        return "\n".join(lines)


def read_crop_references(csv_path: Path | str, crops_dir: Path | str) -> tuple[list[dict], CropReport]:
    """Rows to score (illegible plates and exact duplicates left out) and a report on the table."""
    csv_path, crops_dir = Path(csv_path), Path(crops_dir)
    report = CropReport()
    if not csv_path.is_file():
        report.problems.append(f"{csv_path.name} does not exist; run section 4.3 to create it")
        return [], report
    rows, bad_province, missing = [], [], []
    report.per_jurisdiction = {code: 0 for code in CANADA_JURISDICTIONS}
    for row in _read_rows(csv_path, CROP_COLUMNS):
        report.listed += 1
        if not (crops_dir / row["image_file"]).is_file():
            missing.append(row["image_file"])
            continue
        if row["legible"].lower() in ("no", "n", "false", "0") or row["notes"].lower().startswith("exact duplicate"):
            continue
        code = jurisdiction_code(row["jurisdiction_gt"]) if row["jurisdiction_gt"] else None
        if row["jurisdiction_gt"] and code is None:
            bad_province.append(f"{row['image_file']} ({row['jurisdiction_gt']})")
        serial = normalise_serial(row["serial_gt"])
        if not serial and not code:
            continue  # nothing typed yet: not scored
        rows.append(dict(image_file=row["image_file"], serial_gt=serial, jurisdiction_gt=code or ""))
        report.known_serials += bool(serial)
        report.known_jurisdictions += bool(code)
        if code:
            report.per_jurisdiction[code] += 1
    report.scored = len(rows)
    listed = {_same_name(row["image_file"]) for row in _read_rows(csv_path, CROP_COLUMNS)}
    unlisted = [path.name for path in list_images(crops_dir) if _same_name(path.name) not in listed]
    if unlisted:
        report.warnings.append(f"{len(unlisted)} crop(s) in the folder are not in the table, so they are never scored: " + ", ".join(unlisted[:4]))
    report.missing = sorted(missing)
    if missing:
        report.problems.append(f"{len(missing)} crop(s) in the table are not in the crops folder: " + ", ".join(missing[:4])
                               + ". " + KEEP_ROWS_HINT.format(what="typed references"))
    if bad_province:
        report.problems.append("jurisdiction_gt is not a province, territory or code: " + ", ".join(bad_province[:4]))
    if not rows:
        report.problems.append("no crop has plate text or a province typed yet (fill serial_gt and jurisdiction_gt)")
    return rows, report


def score_crop_ocr(references: list[dict], predictions: dict[str, dict]) -> dict:
    """Plate-text and province accuracy, kept apart. A prediction is {serial, jurisdiction, jurisdiction_status}."""
    serial_rows = [r for r in references if r["serial_gt"]]
    exact = errors = 0
    for ref in serial_rows:
        predicted = normalise_serial(predictions.get(ref["image_file"], {}).get("serial", ""))
        exact += predicted == ref["serial_gt"]
        errors += edit_distance(predicted, ref["serial_gt"])
    province_rows = [r for r in references if r["jurisdiction_gt"]]
    per_province = {code: dict(references=0, correct=0, wrong=0, unread=0) for code in CANADA_JURISDICTIONS}
    for ref in province_rows:
        predicted = predictions.get(ref["image_file"], {}).get("jurisdiction") or ""
        stats = per_province[ref["jurisdiction_gt"]]
        stats["references"] += 1
        key = "unread" if not predicted else "correct" if predicted == ref["jurisdiction_gt"] else "wrong"
        stats[key] += 1
    correct = sum(s["correct"] for s in per_province.values())
    wrong = sum(s["wrong"] for s in per_province.values())
    read = correct + wrong
    return dict(
        serial=dict(references=len(serial_rows), exact=exact, accuracy=exact / len(serial_rows) if serial_rows else None,
                    character_errors=errors),
        jurisdiction=dict(references=len(province_rows), correct=correct, wrong=wrong, unread=len(province_rows) - read,
                          accuracy=correct / len(province_rows) if province_rows else None,
                          precision_when_read=correct / read if read else None),
        per_province=per_province,
        provinces_without_references=sorted(code for code, s in per_province.items() if not s["references"]),
    )


# ----------------------------------------------------------------------------------------------- empty tables
def _bucket(group: str) -> int:
    return int(hashlib.sha1(group.encode("utf-8")).hexdigest()[:8], 16) % 100


def default_split(group: str) -> str:
    """Stable split by group: about 65% train, 17% valid, 18% test; the same group always lands in the same split."""
    bucket = _bucket(group)
    return "train" if bucket < 65 else "valid" if bucket < 82 else "test"


def build_scene_table(scenes_dir: Path | str) -> list[dict[str, str]]:
    """One row per scene, with TODO instead of a box. Each photograph is its own source_group."""
    return [{"image_file": path.name, "split": default_split(path.stem), "source_group": path.stem,
             **{key: PLACEHOLDER for key in BOX}} for path in list_images(scenes_dir)]


def build_crop_table(crops_dir: Path | str) -> list[dict[str, str]]:
    return [{"image_file": path.name, "serial_gt": "", "jurisdiction_gt": "", "legible": "", "notes": ""}
            for path in list_images(crops_dir)]


def ensure_tables(scene_csv: Path | str, scenes_dir: Path | str, crop_csv: Path | str, crops_dir: Path | str) -> dict[str, str]:
    """Create each table only when it is missing; a table that exists is never touched. Returns what was done."""
    done = {}
    for path, rows, columns in ((Path(scene_csv), lambda: build_scene_table(scenes_dir), SCENE_COLUMNS),
                                (Path(crop_csv), lambda: build_crop_table(crops_dir), CROP_COLUMNS)):
        if path.exists():
            done[path.name] = "kept (already exists)"
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        data = rows()
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
            writer.writeheader()
            writer.writerows(data)
        done[path.name] = f"created with {len(data)} row(s)"
    return done


# --------------------------------------------------------------------------- proposals from the base detector
@dataclass
class ProposedDetection:
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 in stored pixels
    confidence: float


class TransformersBoxProposer:
    """RT-DETRv2 from the Hugging Face hub, used only to propose boxes for a person to review.

    It reads the stored pixels (no EXIF rotation) so the boxes match what the converter and the trainer see.
    """

    def __init__(self, model_id: str, device: str | None = None):
        import torch
        from transformers import AutoImageProcessor, RTDetrV2ForObjectDetection

        self._torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.processor = AutoImageProcessor.from_pretrained(model_id, trust_remote_code=False, use_fast=False)
        self.model = RTDetrV2ForObjectDetection.from_pretrained(model_id, trust_remote_code=False).to(self.device).eval()

    def detect(self, pixels: np.ndarray, max_detections: int = 10) -> list[ProposedDetection]:
        torch = self._torch
        height, width = pixels.shape[:2]
        inputs = self.processor(images=Image.fromarray(pixels), return_tensors="pt").to(self.device)
        with torch.no_grad():
            outputs = self.model(**inputs)
        result = self.processor.post_process_object_detection(
            outputs, threshold=0.05, target_sizes=torch.tensor([[height, width]], device=self.device))[0]
        found = [ProposedDetection(tuple(float(v) for v in box.tolist()), float(score))
                 for box, score in zip(result["boxes"], result["scores"])]
        found.sort(key=lambda d: d.confidence, reverse=True)
        return found[:max_detections]


PROPOSAL_COLUMNS = ("image_file", "x", "y", "width", "height", "confidence")


def write_proposals(path: Path | str, proposals: dict[str, list[tuple]]) -> Path:
    """Write the proposals for review. The file is only a record: nothing reads it back as labels."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(PROPOSAL_COLUMNS)
        for image_file in sorted(proposals):
            for x, y, width, height, confidence in proposals[image_file]:
                writer.writerow([image_file, x, y, width, height, round(confidence, 4)])
    return path


# ------------------------------------------------------------------------------------- COCO exported elsewhere
def _coco_file(root: Path, split: str) -> Path:
    for alias in (("valid", "val") if split == "valid" else (split,)):
        for name in ("_annotations.coco.json", "annotations.json"):
            if (root / alias / name).is_file():
                return root / alias / name
    raise FileNotFoundError(f"No COCO file for {split!r} under {root}; expected {root}/{split}/_annotations.coco.json")


def normalise_coco_export(data_dir: Path | str) -> dict[str, dict]:
    """Make a COCO export (for example Roboflow's) usable by the trainer: one class, ``license_plate``, id 1.

    Roboflow adds a placeholder parent class next to the real one, and the notebook checks for exactly one category.
    A split whose boxes use more than one class is refused: this detector has a single class. The first time a file
    is rewritten its original is kept next to it as ``*.original``.
    """
    root = Path(data_dir)
    target = [{"id": 1, "name": "license_plate", "supercategory": "vehicle"}]
    summary = {}
    for split in SPLITS:
        path = _coco_file(root, split)
        payload = json.loads(path.read_text(encoding="utf-8"))
        used = {int(a["category_id"]) for a in payload.get("annotations", [])}
        if len(used) > 1:
            names = {int(c["id"]): c.get("name", "") for c in payload.get("categories", [])}
            raise ValueError(f"{split}: the boxes use {len(used)} classes ({sorted(names.get(i, str(i)) for i in used)}); "
                             "this detector has one class, license plate")
        changed = payload.get("categories") != target or any(int(a["category_id"]) != 1 for a in payload.get("annotations", []))
        if changed:
            backup = path.with_name(path.name + ".original")
            if not backup.exists():
                shutil.copy2(path, backup)
            payload["categories"] = target
            for annotation in payload.get("annotations", []):
                annotation["category_id"] = 1
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        boxed = {int(a["image_id"]) for a in payload.get("annotations", [])}
        summary[split] = dict(images=len(payload.get("images", [])), boxes=len(payload.get("annotations", [])),
                              negatives=sum(int(i["id"]) not in boxed for i in payload.get("images", [])), rewritten=changed)
    return summary


def add_plate_free_to_coco(data_dir: Path | str, wanted: dict[str, int] | None = None) -> list[str]:
    """Same idea as ``make_plate_free_scenes`` for a COCO export: top up each split's images without a box.

    Real images without a box already count, so only the shortfall is made. Each new image is an annotated one with
    its plates painted over, saved next to its source (``*__noplate.jpg``) in the same split and added to the
    annotation file without a box. The first time a file changes, the original is kept as ``*.original``.
    """
    root = Path(data_dir)
    wanted = wanted or {"train": 2, "valid": 2}
    made: list[str] = []
    for split, minimum in wanted.items():
        path = _coco_file(root, split)
        payload = json.loads(path.read_text(encoding="utf-8"))
        boxes: dict[int, list] = {}
        for annotation in payload.get("annotations", []):
            boxes.setdefault(int(annotation["image_id"]), []).append(annotation["bbox"])
        images = payload.get("images", [])
        shortfall = minimum - sum(int(image["id"]) not in boxes for image in images)
        existing = {image["file_name"] for image in images}
        next_id = max((int(image["id"]) for image in images), default=0) + 1
        changed = False
        for image in sorted((i for i in images if int(i["id"]) in boxes), key=lambda i: i["file_name"]):
            if shortfall <= 0:
                break
            source = path.parent / image["file_name"]
            name = f"{Path(image['file_name']).with_suffix('').as_posix()}{NEGATIVE_SUFFIX}.jpg"
            if not source.is_file() or name in existing:
                continue
            with Image.open(source) as opened:
                pixels = np.asarray(opened.convert("RGB")).copy()
            pixels = _paint_over(pixels, [tuple(box) for box in boxes[int(image["id"])]])
            Image.fromarray(pixels).save(path.parent / name, quality=92)
            payload["images"].append({"id": next_id, "file_name": name, "width": pixels.shape[1], "height": pixels.shape[0]})
            next_id += 1
            shortfall -= 1
            changed = True
            made.append(f"{split}/{name}")
        if changed:
            backup = path.with_name(path.name + ".original")
            if not backup.exists():
                shutil.copy2(path, backup)
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return made


def check_coco_export(data_dir: Path | str, *, add_plate_free: bool = False) -> tuple[SceneReport, list[str]]:
    """The checks of ``check_scene_annotations`` for a COCO export, after reducing it to one plate class.

    Returns the report and the plate-free images made (only when ``add_plate_free``).
    """
    report, made = SceneReport(), []
    try:
        counts = normalise_coco_export(data_dir)
        if add_plate_free:
            made = add_plate_free_to_coco(data_dir)
            if made:
                counts = normalise_coco_export(data_dir)
    except (FileNotFoundError, ValueError) as error:
        report.blocking.append(str(error))
        return report, made
    for split, stats in counts.items():
        report.per_split[split] = dict(images=stats["images"], boxes=stats["boxes"], negatives=stats["negatives"])
        report.images += stats["images"]
    for split, minimum in MINIMUM_IMAGES.items():
        if report.per_split[split]["images"] < minimum:
            report.blocking.append(f"{split} has {report.per_split[split]['images']} image(s); at least {minimum} are needed")
    for split, minimum in MINIMUM_NEGATIVES.items():
        if report.per_split[split]["negatives"] < minimum:
            report.blocking.append(
                f"{split} has no image without a plate: add real plate-free photographs to the export or set "
                "ADD_PLATE_FREE_NEGATIVES (SIRAP_CANADA_SYNTH_NEGATIVES=1) to make synthetic ones")
    if all(not stats["boxes"] for stats in counts.values()):
        report.blocking.append("the export has no plate boxes at all")
    return report, made
