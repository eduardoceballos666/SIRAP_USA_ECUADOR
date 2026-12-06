import csv
import json
import unicodedata
from pathlib import Path

import pytest
from PIL import Image

from src import canada_images as images

ROOT = Path(__file__).resolve().parents[1]



def cell_id(cell):
    """A cell's id; Colab's "Save a copy in GitHub" moves it into the cell's metadata."""
    return cell.get("id") or cell.get("metadata", {}).get("id")

def _png(path: Path, size=(8, 5)):
    Image.new("RGB", size, "white").save(path)


def _kinds_file(tmp_path, rows):
    path = tmp_path / "kinds.csv"
    path.write_text("file,kind\n" + "".join(f"{name},{kind}\n" for name, kind in rows), encoding="utf-8")
    return path


def test_the_committed_table_lists_every_image_once_with_a_known_kind():
    kinds = images.load_image_kinds()
    rows = list(csv.DictReader(open(images.DEFAULT_KINDS_CSV, encoding="utf-8")))
    assert len(rows) == len(kinds) == 178
    assert sorted(set(kinds.values())) == sorted(images.KIND_FOLDERS)
    assert sum(kind == images.SCENE for kind in kinds.values()) == 124
    assert sum(kind == images.CROP for kind in kinds.values()) == 54
    assert all(Path(row["file"]).suffix.lower() in images.IMAGE_SUFFIXES for row in rows)
    manifest = ROOT / "datasets/canada/README.md"
    assert "image_kinds.csv" in manifest.read_text(encoding="utf-8")


def test_the_table_rejects_unknown_kinds_repeated_names_paths_and_other_columns(tmp_path):
    with pytest.raises(ValueError, match="must be one of"):
        images.load_image_kinds(_kinds_file(tmp_path, [("a.png", "plate")]))
    with pytest.raises(ValueError, match="listed twice"):
        images.load_image_kinds(_kinds_file(tmp_path, [("a.png", images.SCENE), ("A.PNG", images.CROP)]))
    with pytest.raises(ValueError, match="plain file name"):
        images.load_image_kinds(_kinds_file(tmp_path, [("../a.png", images.SCENE)]))
    other = tmp_path / "other.csv"
    other.write_text("name,type\na.png,whole_scene\n", encoding="utf-8")
    with pytest.raises(ValueError, match="expected the columns"):
        images.load_image_kinds(other)


def test_loose_images_go_to_the_folder_of_their_kind_and_nothing_else_moves(tmp_path):
    for name in ("scene.jpg", "crop.png", "extra.png"):
        _png(tmp_path / name)
    (tmp_path / "notes.txt").write_text("keep", encoding="utf-8")
    kinds = images.load_image_kinds(_kinds_file(tmp_path, [("scene.jpg", images.SCENE), ("crop.png", images.CROP), ("gone.png", images.SCENE)]))

    preview = images.sort_images(tmp_path, kinds, dry_run=True)
    assert sorted(preview.would_move) == [("crop.png", images.CROP), ("scene.jpg", images.SCENE)] and not preview.moved
    assert (tmp_path / "scene.jpg").exists() and not (tmp_path / "whole_scenes").exists()

    report = images.sort_images(tmp_path, kinds)
    assert sorted(report.moved) == [("crop.png", images.CROP), ("scene.jpg", images.SCENE)]
    assert (tmp_path / "whole_scenes/scene.jpg").is_file() and (tmp_path / "cropped_plates/crop.png").is_file()
    assert report.unclassified == ["extra.png"] and (tmp_path / "extra.png").is_file()
    assert report.missing == ["gone.png"]
    assert (tmp_path / "notes.txt").read_text(encoding="utf-8") == "keep"

    again = images.sort_images(tmp_path, kinds)
    assert not again.moved and not again.would_move
    assert again.already_sorted == {"whole_scenes": 1, "cropped_plates": 1}
    assert "moved 0" in again.summary()


def test_a_name_already_in_the_target_folder_is_never_overwritten(tmp_path):
    (tmp_path / "whole_scenes").mkdir()
    _png(tmp_path / "whole_scenes/a.png", (4, 4))
    _png(tmp_path / "a.png", (9, 9))
    report = images.sort_images(tmp_path, images.load_image_kinds(_kinds_file(tmp_path, [("a.png", images.SCENE)])))
    assert report.conflicts == ["a.png"] and not report.moved
    with Image.open(tmp_path / "whole_scenes/a.png") as kept:
        assert kept.size == (4, 4)
    assert (tmp_path / "a.png").is_file()


def test_names_match_across_unicode_forms_and_letter_case(tmp_path):
    drive_name = unicodedata.normalize("NFD", "café-plate.JPG")
    _png(tmp_path / drive_name)
    kinds = images.load_image_kinds(_kinds_file(tmp_path, [(unicodedata.normalize("NFC", "café-plate.jpg"), images.CROP)]))
    report = images.sort_images(tmp_path, kinds)
    assert [kind for _, kind in report.moved] == [images.CROP] and not report.unclassified and not report.missing


def test_explicit_target_folders_are_used(tmp_path):
    _png(tmp_path / "s.png")
    scenes = tmp_path / "elsewhere" / "scenes"
    images.sort_images(tmp_path, images.load_image_kinds(_kinds_file(tmp_path, [("s.png", images.SCENE)])), scenes_dir=scenes)
    assert (scenes / "s.png").is_file()


def test_describing_a_folder_lists_images_in_name_order_and_flags_unreadable_files(tmp_path):
    assert images.list_images(tmp_path / "absent") == [] and images.describe_images(tmp_path / "absent") == []
    _png(tmp_path / "b.png", (10, 4))
    _png(tmp_path / "A.png", (6, 3))
    (tmp_path / "broken.jpg").write_bytes(b"not an image")
    (tmp_path / ".hidden.png").write_bytes(b"x")
    (tmp_path / "readme.txt").write_text("x", encoding="utf-8")
    rows = images.describe_images(tmp_path)
    assert [row["file"] for row in rows] == ["A.png", "b.png", "broken.jpg"]
    assert [(row["width"], row["height"], row["readable"]) for row in rows] == [(6, 3, True), (10, 4, True), (None, None, False)]


def test_the_notebook_loads_both_drive_folders_without_publishing_images():
    cells = json.loads((ROOT / "notebooks/canada/sirap_backend_canada.ipynb").read_text(encoding="utf-8"))["cells"]
    code = "\n".join("".join(cell["source"]) for cell in cells if cell["cell_type"] == "code")
    assert "from src.canada_images import" in code
    assert "DRIVE_SCENES_DIR=DRIVE_DATA_ROOT/'whole_scenes'" in code and "DRIVE_CROPS_DIR=DRIVE_DATA_ROOT/'cropped_plates'" in code
    # the full-scene folder is the source of the COCO conversion in section 5
    assert "DRIVE_MANUAL_SOURCE_IMAGES=DRIVE_SCENES_DIR" in code
    ids = [cell_id(cell) for cell in cells]
    assert len(ids) == len(set(ids))
    tracked = [p for p in (ROOT / "datasets/canada").rglob("*") if p.suffix.lower() in images.IMAGE_SUFFIXES]
    assert not tracked, f"Canadian photographs must stay in Drive, not in the repository: {tracked}"
