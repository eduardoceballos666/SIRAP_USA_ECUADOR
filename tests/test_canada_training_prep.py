import csv
import sys
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from scripts.canada_annotations_to_coco import convert_annotations
from src import canada_training_prep as prep

SCENE_HEADER = ["image_file", "split", "source_group", "x", "y", "width", "height"]



def cell_id(cell):
    """A cell's id; Colab's "Save a copy in GitHub" moves it into the cell's metadata."""
    return cell.get("id") or cell.get("metadata", {}).get("id")

def write_scene(folder: Path, name: str, seed: int, size=(200, 120)):
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8)).save(folder / name)
    return folder / name


def write_table(path: Path, rows, header=SCENE_HEADER):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return path


def good_dataset(tmp_path):
    """Ten train, three valid and three test scenes; one empty scene in train and one in valid."""
    scenes = tmp_path / "whole_scenes"
    rows = []
    for index in range(16):
        split = "train" if index < 10 else "valid" if index < 13 else "test"
        name = f"scene_{index:02d}.jpg"
        write_scene(scenes, name, index)
        empty = index in (0, 10)
        rows.append([name, split, f"scene_{index:02d}"] + (["", "", "", ""] if empty else ["20", "30", "60", "25"]))
    return scenes, write_table(tmp_path / "scenes.csv", rows)


def test_missing_table_blocks_and_says_how_to_create_it(tmp_path):
    report = prep.check_scene_annotations(tmp_path / "nope.csv", tmp_path)
    assert not report.ready and "does not exist" in report.blocking[0]


def test_complete_table_is_ready_and_converts_with_the_repository_converter(tmp_path):
    scenes, table = good_dataset(tmp_path)
    report = prep.check_scene_annotations(table, scenes)
    assert report.ready, report.summary()
    assert report.per_split["train"] == dict(images=10, boxes=9, negatives=1)
    assert report.per_split["valid"]["negatives"] == 1
    summary = convert_annotations(scenes, table, tmp_path / "coco", verify_hashes=True)
    assert summary["train"]["negative_images"] == 1 and summary["valid"]["negative_images"] == 1
    payload = json.loads((tmp_path / "coco/train/_annotations.coco.json").read_text())
    assert len(payload["annotations"]) == 9


def test_todo_placeholders_block_and_are_counted_never_treated_as_empty_scenes(tmp_path):
    scenes, _ = good_dataset(tmp_path)
    table = prep_template(tmp_path, scenes)
    report = prep.check_scene_annotations(table, scenes)
    assert not report.ready
    assert len(report.unannotated) == 16
    assert report.per_split["train"]["negatives"] == 0  # a TODO row is not a plate-free scene
    assert any("TODO" in item for item in report.blocking)
    with pytest.raises(ValueError, match="no num"):
        convert_annotations(scenes, table, tmp_path / "coco")


def prep_template(tmp_path, scenes):
    path = tmp_path / "template.csv"
    prep.ensure_tables(path, scenes, tmp_path / "crops.csv", tmp_path / "crops")
    return path


def test_template_assigns_a_stable_split_and_keeps_a_group_in_one_split(tmp_path):
    scenes, _ = good_dataset(tmp_path)
    rows = prep.build_scene_table(scenes)
    assert {row["split"] for row in rows} <= {"train", "valid", "test"}
    assert all(row["source_group"] == Path(row["image_file"]).stem for row in rows)
    assert rows == prep.build_scene_table(scenes)
    assert prep.default_split("a-vehicle") == prep.default_split("a-vehicle")


def test_ensure_tables_never_overwrites_an_edited_table(tmp_path):
    scenes, _ = good_dataset(tmp_path)
    (tmp_path / "crops").mkdir()
    write_scene(tmp_path / "crops", "plate.png", 99, (80, 40))
    table, crops = tmp_path / "scenes_out.csv", tmp_path / "crops_out.csv"
    first = prep.ensure_tables(table, scenes, crops, tmp_path / "crops")
    assert first[table.name].startswith("created") and first[crops.name].startswith("created")
    table.write_text(table.read_text() + "# edited by hand\n")
    second = prep.ensure_tables(table, scenes, crops, tmp_path / "crops")
    assert second[table.name].startswith("kept") and table.read_text().endswith("# edited by hand\n")


@pytest.mark.parametrize("edit,expected", [
    (lambda rows: rows[3].__setitem__(1, "train" if rows[3][1] != "train" else "test"), "more than one split"),
    (lambda rows: rows[2].__setitem__(3, "1000"), "outside the image"),
    (lambda rows: rows[2].__setitem__(5, "-4"), "outside the image or with no area"),
    (lambda rows: rows[2].__setitem__(4, ""), "missing"),
    (lambda rows: rows[2].__setitem__(2, ""), "no source_group"),
    (lambda rows: rows[2].__setitem__(1, "holdout"), "needs one split"),
    (lambda rows: rows[2].__setitem__(0, "missing.jpg"), "not in the scenes folder"),
])
def test_each_table_mistake_is_reported_before_training(tmp_path, edit, expected):
    scenes, table = good_dataset(tmp_path)
    with open(table, newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    header, body = rows[0], rows[1:]
    if expected == "more than one split":  # two photographs of one vehicle placed in different splits
        body[3][2] = body[4][2] = "same-vehicle"
        body[3][1], body[4][1] = "train", "valid"
    else:
        edit(body)
    write_table(table, body, header)
    report = prep.check_scene_annotations(table, scenes)
    text = report.summary()
    assert not report.ready and expected in text, text


def test_a_split_without_a_plate_free_scene_blocks_training_and_names_both_remedies(tmp_path):
    scenes, table = good_dataset(tmp_path)
    with open(table, newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    for row in rows[1:]:
        if row[3] == "":
            row[3:] = ["10", "10", "50", "20"]
    write_table(table, rows[1:], rows[0])
    report = prep.check_scene_annotations(table, scenes)
    text = "\n".join(report.blocking)
    assert "train has no scene without a plate" in text and "valid has no scene without a plate" in text
    assert "ADD_PLATE_FREE_NEGATIVES" in text


def test_identical_photographs_in_different_splits_are_caught(tmp_path):
    scenes, table = good_dataset(tmp_path)
    (scenes / "scene_15.jpg").write_bytes((scenes / "scene_01.jpg").read_bytes())
    report = prep.check_scene_annotations(table, scenes)
    assert any("same photograph" in item for item in report.blocking), report.summary()


def test_exif_rotation_is_warned_about(tmp_path):
    scenes, table = good_dataset(tmp_path)
    image = Image.open(scenes / "scene_02.jpg")
    exif = image.getexif()
    exif[274] = 6
    image.save(scenes / "scene_02.jpg", exif=exif)
    report = prep.check_scene_annotations(table, scenes)
    assert report.ready and any("EXIF" in item for item in report.warnings)


def test_images_missing_from_the_table_are_reported_not_used(tmp_path):
    scenes, table = good_dataset(tmp_path)
    write_scene(scenes, "extra.jpg", 77)
    report = prep.check_scene_annotations(table, scenes)
    assert report.ready and any("extra.jpg" in item for item in report.warnings)


# ------------------------------------------------------------------------------------------------ proposals
class FakeDetector:
    def __init__(self, table):
        self.table = table
        self.seen = []

    def detect(self, image, max_detections=5):
        self.seen.append(image.shape)
        return [prep.ProposedDetection(*item) for item in self.table.get(image.shape[1], [])]


def test_proposals_cover_only_todo_scenes_use_stored_pixels_and_clip_to_the_image(tmp_path):
    scenes = tmp_path / "scenes"
    write_scene(scenes, "a.jpg", 1, (200, 120))
    write_scene(scenes, "b.jpg", 2, (300, 100))  # nothing detected here
    write_scene(scenes, "done.jpg", 3, (400, 100))
    table = write_table(tmp_path / "t.csv", [
        ["a.jpg", "train", "a", "TODO", "TODO", "TODO", "TODO"],
        ["b.jpg", "train", "b", "TODO", "TODO", "TODO", "TODO"],
        ["done.jpg", "valid", "done", "5", "5", "20", "10"]])
    detector = FakeDetector({200: [((-3.4, 10.2, 120.6, 40.1), 0.91), ((10, 10, 20, 20), 0.2)]})
    proposals = prep.propose_scene_boxes(detector, scenes, table, threshold=0.5)
    assert proposals == {"a.jpg": [(0, 10, 121, 31, 0.91)]}  # low confidence dropped, box clipped and rounded outward
    assert all(shape[:2] != (100, 400) for shape in detector.seen)  # the finished scene was not even read


def test_accepting_proposals_fills_only_todo_rows_and_keeps_a_backup(tmp_path):
    scenes, _ = good_dataset(tmp_path)
    table = write_table(tmp_path / "t.csv", [
        ["scene_00.jpg", "train", "g0", "TODO", "TODO", "TODO", "TODO"],
        ["scene_01.jpg", "train", "g1", "TODO", "TODO", "TODO", "TODO"],
        ["scene_02.jpg", "valid", "g2", "7", "8", "9", "10"]])
    original = table.read_text()
    result = prep.accept_proposals(table, {"scene_00.jpg": [(1, 2, 30, 12, 0.9), (50, 5, 40, 20, 0.7)],
                                           "scene_02.jpg": [(99, 99, 1, 1, 0.9)]})
    assert result == {"images_filled": 1, "boxes_written": 2, "images_left_todo": 1}
    rows = list(csv.DictReader(open(table, encoding="utf-8")))
    assert [(r["image_file"], r["x"]) for r in rows] == [("scene_00.jpg", "1"), ("scene_00.jpg", "50"),
                                                         ("scene_01.jpg", "TODO"), ("scene_02.jpg", "7")]
    assert (tmp_path / "t.before_proposals.csv").read_text() == original
    prep.accept_proposals(table, {})  # a second call keeps the first backup
    assert (tmp_path / "t.before_proposals.csv").read_text() == original


def test_write_proposals_is_a_plain_record(tmp_path):
    path = prep.write_proposals(tmp_path / "out/p.csv", {"b.jpg": [(1, 2, 3, 4, 0.5)], "a.jpg": [(5, 6, 7, 8, 0.25)]})
    lines = path.read_text().splitlines()
    assert lines[0] == "image_file,x,y,width,height,confidence" and lines[1].startswith("a.jpg,5")


# ------------------------------------------------------------------------------- synthetic plate-free scenes
def test_plate_free_scenes_paint_over_the_plate_and_stay_with_their_source_split(tmp_path):
    scenes, table = good_dataset(tmp_path)
    with open(table, newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    for row in rows[1:]:
        if row[3] == "":
            row[3:] = ["10", "10", "50", "20"]
    write_table(table, rows[1:], rows[0])
    assert any("no scene without a plate" in item for item in prep.check_scene_annotations(table, scenes).blocking)
    made = prep.make_plate_free_scenes(table, scenes)
    assert len(made) == 4 and all(name.startswith("synthetic_negatives/") and "__noplate" in name for name in made)
    report = prep.check_scene_annotations(table, scenes)
    assert report.ready, report.summary()
    assert report.per_split["train"]["negatives"] == 2 and report.per_split["valid"]["negatives"] == 2
    assert prep.make_plate_free_scenes(table, scenes) == []  # running it again adds nothing
    summary = convert_annotations(scenes, table, tmp_path / "coco2", verify_hashes=True)
    assert summary["train"]["negative_images"] == 2


# --------------------------------------------------------------------------------------------- crop references
def write_crops(tmp_path, rows):
    crops = tmp_path / "crops"
    crops.mkdir(exist_ok=True)
    for row in rows:
        if not (crops / row[0]).exists():
            write_scene(crops, row[0], 5, (80, 40))
    return crops, write_table(tmp_path / "crops.csv", rows, list(prep.CROP_COLUMNS))


def test_jurisdiction_code_accepts_codes_english_and_french_names():
    assert [prep.jurisdiction_code(x) for x in ("ON", "Ontario", "QUEBEC", "Québec", "Île-du-Prince-Édouard", "NWT",
                                                 "Terre-Neuve-et-Labrador", "nova scotia", "Yukon")] == \
        ["ON", "ON", "QC", "QC", "PE", "NT", "NL", "NS", "YT"]
    assert prep.jurisdiction_code("Texas") is None and prep.jurisdiction_code("") is None


def test_every_province_and_territory_resolves_from_each_printed_name():
    from src.canada_jurisdiction import PRINTED_NAMES
    from src.countries import CANADA_JURISDICTIONS
    assert set(PRINTED_NAMES) == set(CANADA_JURISDICTIONS) and len(CANADA_JURISDICTIONS) == 13
    for code, names in PRINTED_NAMES.items():
        for name in names:
            assert prep.jurisdiction_code(name) == code


def test_crop_references_skip_untyped_illegible_and_duplicate_rows_and_report_gaps(tmp_path):
    crops, table = write_crops(tmp_path, [
        ["a.png", "abcd 123", "Ontario", "yes", ""],
        ["b.png", "", "", "", ""],                       # nothing typed yet
        ["c.png", "XYZ", "", "no", ""],                  # illegible
        ["d.png", "AAA 111", "Quebec", "", "exact duplicate of a.png"],
        ["e.png", "", "British Columbia", "", ""]])
    rows, report = prep.read_crop_references(table, crops)
    assert rows == [dict(image_file="a.png", serial_gt="ABCD123", jurisdiction_gt="ON"),
                    dict(image_file="e.png", serial_gt="", jurisdiction_gt="BC")]
    assert report.ready and report.listed == 5 and report.scored == 2
    assert report.known_serials == 1 and report.known_jurisdictions == 2
    text = report.summary()
    assert "ON 1" in text and "BC 1" in text and "AB" in text.split("no reference crop")[1]


def test_a_listed_photo_missing_from_the_folder_says_to_sort_again_and_never_to_delete_its_row(tmp_path):
    scenes, table = good_dataset(tmp_path)
    (scenes / "scene_03.jpg").rename(tmp_path / "scene_03.jpg")  # still loose in datasets/canada
    report = prep.check_scene_annotations(table, scenes)
    assert not report.ready and report.missing == ["scene_03.jpg"]
    text = "\n".join(report.blocking)
    assert "not in the scenes folder" in text and "section 4.1 again" in text and "Do not delete these rows" in text
    crops, crop_table = write_crops(tmp_path / "c" if (tmp_path / "c").mkdir() is None else tmp_path,
                                    [["a.png", "ABC123", "ON", "", ""], ["b.png", "XYZ9", "QC", "", ""]])
    (crops / "b.png").unlink()
    _, crop_report = prep.read_crop_references(crop_table, crops)
    assert crop_report.missing == ["b.png"] and "Do not delete these rows" in "\n".join(crop_report.problems)


def test_webp_photos_the_session_cannot_read_ask_for_a_restart_not_for_deleting_rows(tmp_path, monkeypatch):
    scenes, table = good_dataset(tmp_path)
    Image.open(scenes / "scene_03.jpg").save(scenes / "scene_03.jpg", format="WEBP")  # a WEBP saved as .jpg
    real_open = prep.Image.open

    def open_without_webp(path, *args, **kwargs):  # what a session with a stale Pillow does
        if prep._is_webp(Path(path)):
            raise prep.Image.UnidentifiedImageError(f"cannot identify image file {path!r}")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(prep.Image, "open", open_without_webp)
    text = "\n".join(prep.check_scene_annotations(table, scenes).blocking)
    assert "cannot be opened as an image: scene_03.jpg" in text
    assert "1 of them are WEBP" in text and "Restart session" in text and "Do not delete these rows" in text


def test_a_damaged_file_says_to_replace_it_and_keep_the_row(tmp_path):
    scenes, table = good_dataset(tmp_path)
    (scenes / "scene_03.jpg").write_bytes(b"not an image")
    text = "\n".join(prep.check_scene_annotations(table, scenes).blocking)
    assert "cannot be opened as an image" in text and "Replace a damaged file" in text and "WEBP" not in text


def test_accented_names_written_two_ways_are_the_same_file(tmp_path):
    import unicodedata
    scenes, table = good_dataset(tmp_path)
    nfd = unicodedata.normalize("NFD", "Gaspésie_1.jpg")
    write_scene(scenes, nfd, 99)
    with open(table, "a", newline="", encoding="utf-8") as handle:
        csv.writer(handle, lineterminator="\n").writerow([nfd, "train", "gaspesie", "20", "30", "60", "25"])
    report = prep.check_scene_annotations(table, scenes)
    assert report.ready, report.summary()
    unlisted_warning = [w for w in report.warnings if "not in the table" in w]
    assert not unlisted_warning
    crops, crop_table = write_crops(tmp_path / "k" if (tmp_path / "k").mkdir() is None else tmp_path,
                                    [[unicodedata.normalize("NFC", "québec.png"), "ABC123", "QC", "", ""]])
    (crops / unicodedata.normalize("NFC", "québec.png")).rename(crops / unicodedata.normalize("NFD", "québec.png"))
    _, crop_report = prep.read_crop_references(crop_table, crops)
    assert not [w for w in crop_report.warnings if "not in the table" in w]


def test_crop_reference_problems_block(tmp_path):
    crops, table = write_crops(tmp_path, [["a.png", "ABC", "Texas", "", ""], ["b.png", "", "", "", ""]])
    (crops / "b.png").unlink()
    _, report = prep.read_crop_references(table, crops)
    assert not report.ready
    text = "\n".join(report.problems)
    assert "not in the crops folder" in text and "Texas" in text
    _, empty = prep.read_crop_references(tmp_path / "missing.csv", crops)
    assert not empty.ready and "does not exist" in empty.problems[0]
    crops2, table2 = write_crops(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, [["z.png", "", "", "", ""]])
    _, nothing = prep.read_crop_references(table2, crops2)
    assert not nothing.ready and "no crop has plate text or a province typed" in nothing.problems[0]


def test_ocr_scoring_keeps_serial_and_province_apart_and_never_counts_unread_as_correct():
    references = [dict(image_file="a", serial_gt="ABC123", jurisdiction_gt="ON"),
                  dict(image_file="b", serial_gt="XYZ789", jurisdiction_gt="QC"),
                  dict(image_file="c", serial_gt="", jurisdiction_gt="BC"),
                  dict(image_file="d", serial_gt="QQ11", jurisdiction_gt="")]
    predictions = {"a": dict(serial="abc-123", jurisdiction="ON"),
                   "b": dict(serial="XYZ780", jurisdiction="ON"),   # wrong digit, wrong province
                   "c": dict(serial="", jurisdiction=None)}          # province not read
    result = prep.score_crop_ocr(references, predictions)
    assert result["serial"] == dict(references=3, exact=1, accuracy=1 / 3, character_errors=0 + 1 + 4)
    juris = result["jurisdiction"]
    assert (juris["references"], juris["correct"], juris["wrong"], juris["unread"]) == (3, 1, 1, 1)
    assert juris["accuracy"] == pytest.approx(1 / 3) and juris["precision_when_read"] == pytest.approx(1 / 2)
    assert result["per_province"]["QC"] == dict(references=1, correct=0, wrong=1, unread=0)
    assert "AB" in result["provinces_without_references"] and "ON" not in result["provinces_without_references"]


def test_scoring_with_nothing_to_score_does_not_divide_by_zero():
    result = prep.score_crop_ocr([], {})
    assert result["serial"]["accuracy"] is None and result["jurisdiction"]["precision_when_read"] is None


# ------------------------------------------------------------------------------------------ external COCO export
def write_coco(folder: Path, categories, annotations, images=3):
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"images": [{"id": i, "file_name": f"i{i}.jpg", "width": 100, "height": 50} for i in range(images)],
               "annotations": annotations, "categories": categories}
    (folder / "_annotations.coco.json").write_text(json.dumps(payload))


def test_roboflow_style_export_becomes_one_class_and_keeps_its_original(tmp_path):
    parent = {"id": 0, "name": "license-plates", "supercategory": "none"}
    child = {"id": 1, "name": "plate", "supercategory": "license-plates"}
    for split in ("train", "valid", "test"):
        write_coco(tmp_path / split, [parent, child],
                   [{"id": 1, "image_id": 0, "category_id": 1, "bbox": [1, 2, 3, 4], "area": 12, "iscrowd": 0}])
    summary = prep.normalise_coco_export(tmp_path)
    assert summary["train"] == dict(images=3, boxes=1, negatives=2, rewritten=True)
    payload = json.loads((tmp_path / "train/_annotations.coco.json").read_text())
    assert [c["name"] for c in payload["categories"]] == ["license_plate"] and payload["annotations"][0]["category_id"] == 1
    assert (tmp_path / "train/_annotations.coco.json.original").exists()
    again = prep.normalise_coco_export(tmp_path)
    assert again["train"]["rewritten"] is False  # nothing left to change; the original is not overwritten


def test_export_with_two_real_classes_is_refused(tmp_path):
    cats = [{"id": 1, "name": "plate"}, {"id": 2, "name": "car"}]
    for split in ("train", "valid", "test"):
        write_coco(tmp_path / split, cats, [
            {"id": 1, "image_id": 0, "category_id": 1, "bbox": [1, 2, 3, 4]},
            {"id": 2, "image_id": 1, "category_id": 2, "bbox": [1, 2, 3, 4]}])
    with pytest.raises(ValueError, match="one class"):
        prep.normalise_coco_export(tmp_path)


def test_export_missing_a_split_says_which(tmp_path):
    write_coco(tmp_path / "train", [{"id": 1, "name": "plate"}], [])
    with pytest.raises(FileNotFoundError, match="valid"):
        prep.normalise_coco_export(tmp_path)


def test_valid_folder_may_be_called_val(tmp_path):
    for split in ("train", "val", "test"):
        write_coco(tmp_path / split, [{"id": 5, "name": "plate"}],
                   [{"id": 1, "image_id": 0, "category_id": 5, "bbox": [1, 2, 3, 4]}])
    assert prep.normalise_coco_export(tmp_path)["valid"]["boxes"] == 1


def test_small_crops_load_without_the_upload_size_floor(tmp_path):
    path = write_scene(tmp_path, "tiny.png", 3, (90, 45))
    pixels = prep.load_crop_rgb(path)
    assert pixels.shape == (45, 90, 3) and pixels.dtype == np.uint8


def test_crops_missing_from_the_table_are_noted_not_scored(tmp_path):
    crops, table = write_crops(tmp_path, [["a.png", "ABC123", "Ontario", "", ""]])
    write_scene(crops, "new.png", 8, (80, 40))
    rows, report = prep.read_crop_references(table, crops)
    assert report.ready and len(rows) == 1 and any("new.png" in note for note in report.warnings)
    assert "note:" in report.summary()


# ----------------------------------------------------------------------------------------- notebook wiring
NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks/canada/sirap_backend_canada.ipynb"


def notebook_cells():
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    return {cell_id(cell): "".join(cell["source"]) for cell in cells}, [cell_id(cell) for cell in cells]


def test_one_switch_drives_the_whole_canada_run():
    sources, order = notebook_cells()
    switches = sources["usa-seed2-003"]
    assert "RUN_CANADA_TRAINING = os.environ.get('SIRAP_CANADA_TRAIN','1') == '1'" in switches
    assert "RUN_RESEARCH_WORKFLOW = RUN_CANADA_TRAINING" in switches
    assert "INSTALL_RESEARCH_DEPENDENCIES = RUN_CANADA_TRAINING" in switches
    assert "RUN_INTERNAL_HOLDOUT = False" in switches
    assert "RUN_FINAL_TRAINING = RUN_CANADA_TRAINING" in sources["usa-seed2-026"]
    assert "(not USE_EXTERNAL_COCO) and SCENE_INPUTS_READY" in sources["usa-seed2-013"]
    assert "RUN_COCO_CONVERSION = False" not in "\n".join(sources.values())
    assert "RUN_RESEARCH_WORKFLOW = False" not in switches


def test_inputs_are_checked_before_conversion_and_training_and_missing_inputs_skip_training_only():
    sources, order = notebook_cells()
    check = sources["canada-training-inputs-check"]
    # nothing is trained, the run goes on to the OCR check, and stopping instead is one variable away
    assert "RUN_CANADA_TRAINING = RUN_RESEARCH_WORKFLOW = False" in check and "SIRAP_CANADA_STOP_IF_NOT_READY" in check
    assert "eight-photo workflow" not in "\n".join(sources.values())
    assert order.index("canada-training-inputs-check") < order.index("usa-seed2-013") < order.index("usa-seed2-026")
    assert order.index("canada-drive-images-load") < order.index("canada-training-inputs")
    for needed in ("prep.ensure_tables", "prep.check_scene_annotations", "raise RuntimeError", "GPU_AVAILABLE", "SCENE_INPUTS_READY"):
        assert needed in check
    assert "ACCEPT_PROPOSED_BOXES" in check and "proposals" in check
    training = sources["usa-seed2-026"]
    assert "from src.train import train_detector" in training and "from src.evaluate import evaluate_detector" in training


def test_photos_shown_late_by_drive_are_looked_for_again_and_the_tables_are_kept():
    sources, order = notebook_cells()
    load, check = sources["canada-drive-images-load"], sources["canada-training-inputs-check"]
    assert "for attempt in range(2):" in load and "sort_report.missing" in load and "time.sleep(15)" in load
    assert "Do not delete their rows" in load
    # a copy of both tables from the start of the run, made before anything can change them
    assert "archives'/'tables'/RUN_STAMP" in check
    first_change = min(check.index("prep.make_plate_free_scenes"), check.index("prep.accept_proposals"))
    assert check.index("TABLES_SNAPSHOT_DIR") < first_change
    assert "if scene_report.missing and SORT_CANADIAN_IMAGES:" in check and "sort_images(DRIVE_DATA_ROOT" in check
    assert "Do not delete rows from the tables" in check
    assert "RUN_CANADA_TRAINING = RUN_RESEARCH_WORKFLOW = False" in check


def test_section_1_restarts_the_session_when_colab_keeps_an_older_pillow_in_memory():
    sources, order = notebook_cells()
    install = sources["usa-seed2-005"]
    assert "sys.modules.get(module_name)" in install and "('pillow', 'PIL')" in install
    assert "RESTARTING THE SESSION ONCE" in install and "os.kill(os.getpid(), 9)" in install
    assert install.index("--require-hashes") < install.index("STALE_PACKAGES") < install.index("os.kill(os.getpid(), 9)")


def test_section_1_forgets_repo_modules_left_in_memory_by_an_earlier_run(capsys):
    # A second run in the same Colab session pulls new code, but Python keeps the modules it imported before.
    import types
    sources, _ = notebook_cells()
    install = sources["usa-seed2-005"]
    start, end = install.index("STALE_MODULES = "), install.index("# Colab's own kernel runs on these packages.")
    assert install.index('"pull", "--ff-only"') < start
    saved = dict(sys.modules)
    try:
        from src import usa_notebook as old
        sys.modules["api.fake_old"] = types.ModuleType("api.fake_old")
        exec(compile(install[start:end], "section 1", "exec"), {"sys": sys})
        assert "src.usa_notebook" not in sys.modules and "api.fake_old" not in sys.modules
        assert "pytest" in sys.modules  # nothing outside the repository is touched
        from src import usa_notebook as fresh
        assert fresh is not old and hasattr(fresh, "evaluate_api_pilot")
        assert "Reloading" in capsys.readouterr().out
    finally:
        sys.modules.clear(); sys.modules.update(saved)


def test_training_says_clearly_when_the_repo_folder_datasets_stands_in_for_the_library(monkeypatch):
    import types
    from src import train
    monkeypatch.setitem(sys.modules, "datasets", types.ModuleType("datasets"))  # the data folder, as a namespace
    with pytest.raises(RuntimeError, match="pip install datasets"):
        train.require_hf_datasets()
    library = types.ModuleType("datasets")
    library.Dataset = object
    monkeypatch.setitem(sys.modules, "datasets", library)
    train.require_hf_datasets()  # the real library: nothing to say


def test_section_1_installs_the_datasets_library_and_explains_the_automatic_restart():
    sources, order = notebook_cells()
    install = sources["usa-seed2-005"]
    assert "'datasets>=2.19'" in install and "'scipy>=1.11'" in install
    # The restart is automatic (the kernel ends itself); it says so, and what to do once Colab reconnects, first.
    assert "expected on a new runtime, not a bug" in install and "Ejecutar todas" in install
    assert "always starting again from sections 0, 1 and 2" in install
    assert "await connected: disconnected" in install
    kill = install.index("os.kill(os.getpid(), 9)")
    assert install.index("print('=' * 78)") < install.index("sys.stdout.flush()") < kill


def test_section_1_never_changes_the_packages_colabs_kernel_runs_on():
    # With another IPython (or ipykernel, tornado, pyzmq...) Colab's kernel cannot start after the restart and Colab
    # only shows "await connected: disconnected".
    sources, order = notebook_cells()
    install = sources["usa-seed2-005"]
    assert "'ipython>=8'" not in install and "ipython>=" not in install
    for name in ("ipython", "ipykernel", "tornado", "pyzmq", "prompt-toolkit"):
        assert f"'{name}'" in install
    first_install = install.index("'--require-hashes'")
    assert install.index("KERNEL_VERSIONS = installed_versions(KERNEL_PACKAGES)") < first_install
    last_install = install.index("'scipy>=1.11'")
    assert last_install < install.index("KERNEL_CHANGED = ") < install.index("STALE_PACKAGES")
    assert "'--no-deps'" in install


def test_sections_19_20_and_22_read_the_pilot_bundle_through_the_canadian_wrappers():
    # Section 2 imports these from src.canada_notebook, which already reads the bundle as Canadian.
    sources, _ = notebook_cells()
    assert "evaluate_api_pilot,load_pilot_reference" in sources["usa-seed2-007"]
    assert "from src.canada_notebook import" in sources["usa-seed2-007"]
    for cid in ("usa-seed2-049", "usa-seed2-055"):
        assert "load_pilot_reference(PILOT8_ROOT,PILOT8_REFERENCE)" in sources[cid]
    code = sources["usa-seed2-051"]
    assert "evaluate_api_pilot(PILOT8_ROOT,PILOT8_OUTPUT_DIR,PILOT8_REFERENCE,get_runtime_pipeline())" in code
    assert code.index("Path(PILOT8_REFERENCE).is_file()") < code.index("evaluate_api_pilot(")
    assert code.index("globals().get('SHARED_RUNTIME_READY', False)") < code.index("evaluate_api_pilot(")
    assert "os.environ.get('SIRAP_NOTEBOOK_RUN_PILOT8','1') == '1'" in sources["usa-seed2-003"]


def test_cells_after_section_12_do_not_need_names_only_sections_3_to_12_define():
    # People often run 0-2 and then jump to 13 or later; these names used to come from 4.2, 10 and 12.1.
    sources, _ = notebook_cells()
    paths = sources["usa-seed2-007"]
    assert "CROPS_CSV=DRIVE_DATA_ROOT/'manual_crop_references.csv'" in paths
    assert "def publish_metrics_to_github(paths, message):" in paths
    final = sources["usa-seed2-055"]
    assert final.index("SELECTED_MODEL=globals().get('SELECTED_MODEL') or validate_selection()") < final.index("SELECTED_MODEL['artifact_revision']")


def test_section_22_checks_its_helpers_before_it_records_the_one_time_attempt(tmp_path):
    import json as json_module
    from pathlib import Path
    sources, _ = notebook_cells()
    code = sources["usa-seed2-055"]
    assert "INDEPENDENT_COCO_DIR=DRIVE_DATA_ROOT/'independent_coco'" in code
    assert "RUN_FINAL_TEST_EVALUATION = False" in code  # still one deliberate switch (and the test is already done)
    assert code.index("needed=[name for name in") < code.index("attempt.open('x'")
    ns = dict(json=json_module, Path=Path, METRICS_DIR=tmp_path, DRIVE_DATA_ROOT=tmp_path,
              validate_selection=lambda: {"artifact_revision": "c" * 40})
    run = code.replace("RUN_FINAL_TEST_EVALUATION = False", "RUN_FINAL_TEST_EVALUATION = True")
    with pytest.raises(RuntimeError, match="Nothing was run or recorded. First run sections 13, 15 and 20"):
        exec(compile(run, "section 22", "exec"), ns)
    assert list(tmp_path.iterdir()) == []  # no attempt marker, no report


def test_colab_saves_the_notebooks_without_cell_outputs():
    # Colab saves straight to GitHub; outputs once carried third-party photographs into the public history.
    import json
    from pathlib import Path
    for path in sorted(Path(__file__).resolve().parents[1].glob("notebooks/*/sirap_backend_*.ipynb")):
        assert json.loads(path.read_text(encoding="utf-8"))["metadata"]["colab"]["private_outputs"] is True, path.name


def test_every_notebook_call_fits_the_function_section_2_imports():
    # A call with an argument the imported function does not take fails only in Colab, with the private model loaded.
    import ast
    import inspect
    import re
    from src import canada_notebook
    sources, order = notebook_cells()
    imported = re.search(r"from src\.canada_notebook import \(([^)]*)\)", sources["usa-seed2-007"]).group(1)
    names = {name.strip() for name in imported.split(",") if name.strip()}
    assert {"evaluate_api_pilot", "load_pilot_reference"} <= names
    checked = 0
    for cid in order:
        code = "\n".join("pass" if line.lstrip().startswith(("!", "%")) else line for line in sources[cid].splitlines())
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue  # markdown
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in names:
                if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                    continue
                signature = inspect.signature(getattr(canada_notebook, node.func.id))
                try:
                    signature.bind(*node.args, **{k.arg: k.value for k in node.keywords})
                except TypeError as problem:
                    raise AssertionError(f"{cid}: {node.func.id}(...) does not fit {signature}: {problem}")
                checked += 1
    assert checked >= 4


def test_sections_15_17_and_18_skip_with_a_message_when_data_or_model_is_missing():
    sources, _ = notebook_cells()
    for cid, flag in (("usa-seed2-032", "RUN_VALIDATION_AUDIT"), ("usa-seed2-045", "RUN_ROBUSTNESS_TEST"),
                      ("usa-seed2-047", "RUN_LATENCY_TEST")):
        code = sources[cid]
        assert "raise RuntimeError" not in code
        assert f"if {flag} and not (DATA_READY and globals().get('SHARED_RUNTIME_READY', False)):" in code
        assert code.index("skipped: it needs the validation split") < code.index(f"elif {flag}:")


def test_section_20_after_a_restart_asks_for_sections_0_to_2_not_that_it_is_disabled(capsys):
    # After section 1 restarts the session, only this cell's own defaults exist: on, with no paths.
    sources, _ = notebook_cells()
    called = []
    ns = dict(evaluate_api_pilot=lambda *a, **k: called.append(a), get_runtime_pipeline=lambda: called.append("pipeline"))
    exec(compile(sources["usa-seed2-051"], "section 20", "exec"), ns)
    out = capsys.readouterr().out
    assert called == [] and ns["pilot8_report"] is None
    assert "disabled" not in out and "Section 20 skipped. Missing:" in out
    assert "sections 0-2 in this session" in out and "Run 0, 1 and 2, then 13, then this section" in out


def test_section_20_without_the_bundle_or_the_model_says_what_is_missing(tmp_path, capsys):
    from pathlib import Path
    sources, _ = notebook_cells()
    called = []
    ns = dict(RUN_8_IMAGE_PILOT=True, PILOT8_ROOT=tmp_path, PILOT8_REFERENCE=tmp_path / "referencia_humana_8_fotos.json",
              PILOT8_OUTPUT_DIR=tmp_path / "out", DRIVE_PRIVATE_EVALUATION_DIR=None, METRICS_DIR=None,
              SHARED_RUNTIME_READY=False, Path=Path, evaluate_api_pilot=lambda *a, **k: called.append(a),
              get_runtime_pipeline=lambda: called.append("pipeline"))
    exec(compile(sources["usa-seed2-051"], "section 20", "exec"), ns)
    out = capsys.readouterr().out
    assert called == [] and ns["pilot8_report"] is None
    assert "Section 20 skipped. Missing:" in out
    assert "referencia_humana_8_fotos.json was not found" in out and "section 13 did not load it" in out


def _section_13_helpers(monkeypatch, responses, env_token="", colab=None):
    """Run section 13's helper definitions with fake Hugging Face answers and, optionally, fake Colab secrets.

    ``colab`` is None outside Colab, a string for the secret's value, or an exception class name Colab raises."""
    import os
    import types
    import requests as real_requests
    sources, order = notebook_cells()
    code = sources["usa-seed2-028"]
    helpers = code[: code.index("if not RUN_MODEL_DIAGNOSTICS:")]
    calls = []

    def answer(method):
        def fake(url, headers=None, **kwargs):
            calls.append((method, url, headers))
            status, body = responses[method]
            if isinstance(status, Exception):
                raise status
            return type("Response", (), {"status_code": status, "ok": status < 400, "json": lambda self: body})()
        return fake

    monkeypatch.setattr(real_requests, "get", answer("get"))
    monkeypatch.setattr(real_requests, "head", answer("head"))
    monkeypatch.delenv("SIRAP_USA_DETECTOR_DIR", raising=False)
    if env_token:
        monkeypatch.setenv("SIRAP_USA_MODEL_TOKEN", env_token)
    else:
        monkeypatch.delenv("SIRAP_USA_MODEL_TOKEN", raising=False)
    if colab is None:
        monkeypatch.setitem(sys.modules, "google.colab", None)  # import fails: not in Colab
    else:
        userdata = types.ModuleType("google.colab.userdata")
        errors = {name: type(name, (Exception,), {}) for name in ("NotebookAccessError", "SecretNotFoundError")}

        secrets = colab if isinstance(colab, dict) else {"SIRAP_USA_MODEL_TOKEN": colab}

        def get(key):
            value = secrets.get(key, "SecretNotFoundError")
            if value in errors:
                raise errors[value](key)
            return value

        userdata.get = get
        package = types.ModuleType("google.colab")
        package.userdata = userdata
        monkeypatch.setitem(sys.modules, "google.colab", package)
        monkeypatch.setitem(sys.modules, "google.colab.userdata", userdata)
    namespace = {"json": json, "os": os, "Path": Path, "REPO_ROOT": NOTEBOOK.parents[2]}
    exec(compile(helpers, "section 13", "exec"), namespace)
    return namespace, calls


OK_ANSWERS = {"get": (200, {"name": "eduardo", "auth": {"accessToken": {"role": "write"}}}), "head": (200, {})}


def test_in_colab_only_the_secret_counts_never_an_older_value_from_the_session(monkeypatch):
    import os
    ns, calls = _section_13_helpers(monkeypatch, OK_ANSWERS, env_token="hf_OLDrefreshedAway", colab=' "hf_NEWtoken12SYBv"\n')
    token, described, problem = ns["current_model_token"]()
    assert token == "hf_NEWtoken12SYBv" and problem == ""
    assert described == "the Colab secret SIRAP_USA_MODEL_TOKEN (hf_…SYBv, 17 characters)"
    assert ns["model_access_problem"](token, described) == ""
    assert calls[0][1].endswith("/eduardoceballos/SIRAP_USA_seed2/resolve/ceaf7b0c692df45f9692ac0817571ea006dd8c08/sirap_openvino.json")
    assert calls[0][2] == {"Authorization": "Bearer hf_NEWtoken12SYBv"}


def test_a_secret_colab_will_not_give_says_why(monkeypatch):
    import os
    for error, expected in (("NotebookAccessError", 'switch on "Notebook access"'),
                            ("SecretNotFoundError", "no Colab secret named exactly SIRAP_USA_MODEL_TOKEN")):
        ns, _ = _section_13_helpers(monkeypatch, OK_ANSWERS, env_token="hf_OLDrefreshedAway", colab=error)
        token, described, problem = ns["current_model_token"]()
        assert token == "" and expected in problem
    ns, _ = _section_13_helpers(monkeypatch, OK_ANSWERS, colab="   ")
    assert "is empty" in ns["current_model_token"]()[2]
    ns, _ = _section_13_helpers(monkeypatch, OK_ANSWERS, colab="github_pat_11ABCDEF")
    problem = ns["current_model_token"]()[2]
    assert "does not look like a Hugging Face token" in problem and "github_pat_11ABCDEF" not in problem


def test_section_13_says_exactly_why_the_application_model_cannot_be_read(monkeypatch):
    ns, _ = _section_13_helpers(monkeypatch, OK_ANSWERS, env_token='  "hf_abc123xyz"\n')
    token, described, problem = ns["current_model_token"]()  # outside Colab: the environment
    assert token == "hf_abc123xyz" and problem == ""
    assert described == "the environment variable SIRAP_USA_MODEL_TOKEN (hf_…3xyz, 12 characters)"
    ns, _ = _section_13_helpers(monkeypatch, {"get": (401, {}), "head": (401, {})})
    refused = ns["model_access_problem"]("hf_badtoken99", "the Colab secret (hf_…en99, 13 characters)")
    assert "does not accept the token from the Colab secret (hf_…en99" in refused and "hf_badtoken99" not in refused
    ns, _ = _section_13_helpers(monkeypatch, {"get": OK_ANSWERS["get"], "head": (404, {})})
    scoped = ns["model_access_problem"]("hf_scoped", "the Colab secret")
    assert "works (account eduardo, type write) but cannot read eduardoceballos/SIRAP_USA_seed2 (HTTP 404)" in scoped
    import requests as real_requests
    ns, _ = _section_13_helpers(monkeypatch, {"get": (200, {}), "head": (real_requests.ConnectionError("x"), {})})
    assert "could not be reached" in ns["model_access_problem"]("hf_x", "the Colab secret")


def _run_section_13(monkeypatch, tmp_path, responses, colab):
    """Run the whole section 13 cell with fake secrets, Hugging Face answers and a fake application pipeline."""
    ns, calls = _section_13_helpers(monkeypatch, responses, env_token="hf_OLDvalueLeftInSession", colab=colab)
    sources, order = notebook_cells()
    code = sources["usa-seed2-028"]
    profile = {"seed": 2, "artifact_revision": "ceaf7b0c", "checkpoint": str(tmp_path)}
    detector = type("Detector", (), {"core": type("Core", (), {"available_devices": ["CPU"]})()})()
    ns.update(RUN_MODEL_DIAGNOSTICS=True, DETECTION_THRESHOLD=0.70, RUNTIME_RECORD_PATH=tmp_path / "profile.json",
              save_metrics_to_drive=lambda paths: [], runtime_profile=lambda pipeline: profile,
              get_runtime_pipeline=lambda: type("Pipeline", (), {"detector": detector})())
    exec(compile(code[code.index("if not RUN_MODEL_DIAGNOSTICS:"):], "section 13", "exec"), ns)
    return ns, calls


def test_an_s3_key_in_the_model_secret_falls_back_to_hf_token(monkeypatch, tmp_path, capsys):
    import os
    secrets = {"SIRAP_USA_MODEL_TOKEN": "HFAKYgmYU7R2PngrjSavb16aXtsybmi", "HF_TOKEN": "hf_publishWriteToken0gBSk"}
    ns, calls = _run_section_13(monkeypatch, tmp_path, OK_ANSWERS, secrets)
    out = capsys.readouterr().out
    assert ns["SHARED_RUNTIME_READY"] is True and os.environ["SIRAP_USA_MODEL_TOKEN"] == "hf_publishWriteToken0gBSk"
    assert "Token accepted, from the Colab secret HF_TOKEN (hf_…gBSk, 25 characters)" in out
    assert "hf_publishWriteToken0gBSk" not in out and "HFAKYgmYU7R2PngrjSavb16aXtsybmi" not in out
    assert [c[2]["Authorization"] for c in calls] == ["Bearer hf_publishWriteToken0gBSk"]  # the S3 key is never sent


def test_when_no_secret_can_read_the_model_both_causes_are_listed_and_no_value_is_left(monkeypatch, tmp_path, capsys):
    import os
    secrets = {"SIRAP_USA_MODEL_TOKEN": "HFAKYgmYU7R2PngrjSavb16aXtsybmi", "HF_TOKEN": "hf_revokedToken99"}
    ns, _ = _run_section_13(monkeypatch, tmp_path, {"get": (401, {}), "head": (401, {})}, secrets)
    out = capsys.readouterr().out
    assert ns["SHARED_RUNTIME_READY"] is False and "SIRAP_USA_MODEL_TOKEN" not in os.environ
    assert "APPLICATION MODEL NOT LOADED: no secret could read the model." in out
    assert "- SIRAP_USA_MODEL_TOKEN: the token from the Colab secret SIRAP_USA_MODEL_TOKEN (HFA…ybmi, 31 characters) does not look like a Hugging Face token" in out
    assert "- HF_TOKEN: Hugging Face does not accept the token from the Colab secret HF_TOKEN (hf_…en99, 17 characters)" in out


def test_section_13_loads_only_after_the_token_check_and_14_25_need_the_loaded_model():
    sources, order = notebook_cells()
    code = sources["usa-seed2-028"]
    assert code.index("SHARED_RUNTIME_READY = False") < code.index("token, described, problem = current_model_token(secret_name)")
    assert code.index("problem = model_access_problem(token, described)") < code.index("runtime_pipeline = get_runtime_pipeline()")
    assert "print(token" not in code and "print(value" not in code
    for cid in ("usa-seed2-030", "usa-seed2-063"):
        assert sources[cid].startswith("if SHARED_RUNTIME_READY:")
    assert 'os.environ.get("SIRAP_CANADA_RUN_MODEL", "1") == "1"' in sources["usa-seed2-003"]


def test_section_6_is_off_by_default_and_only_runs_when_asked():
    sources, _ = notebook_cells()
    holdout = sources["usa-seed2-015"]
    assert holdout.startswith("if RUN_RESEARCH_WORKFLOW and RUN_INTERNAL_HOLDOUT:")
    assert "MINIMUM_TEST_IMAGES = 400" in holdout  # unchanged for anyone who turns it on


def test_crop_ocr_section_scores_serial_and_province_apart_and_accepts_small_crops():
    sources, order = notebook_cells()
    cell = sources["canada-crop-ocr-run"]
    assert order.index("canada-crop-ocr-run") > order.index("usa-seed2-049")
    for needed in ("read_canada_jurisdiction", "PlateReader(OCR_MODEL_NAME)", "prep.load_crop_rgb", "prep.score_crop_ocr", "prep.read_crop_references"):
        assert needed in cell
    assert "load_image(" not in cell  # the app's loader refuses crops under 160 px
    assert "RUN_CANADA_OCR_CHECK" in cell


def test_every_code_cell_still_compiles_and_ids_are_unique():
    import ast
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    ids = [cell_id(cell) for cell in cells]
    assert len(ids) == len(set(ids))
    for cell in cells:
        if cell["cell_type"] == "code":
            ast.parse("".join(cell["source"]))
            assert cell["outputs"] == [] and cell["execution_count"] is None


# ------------------------------------------------------------------- plate-free images in a COCO export
def coco_export(tmp_path, negatives=None, per_split=12):
    """A Roboflow-style export: images sit next to the annotation file; ``negatives`` maps split -> real empty images."""
    negatives = negatives or {}
    cats = [{"id": 0, "name": "license-plates", "supercategory": "none"}, {"id": 1, "name": "plate", "supercategory": "license-plates"}]
    for split in ("train", "valid", "test"):
        folder = tmp_path / split
        images, annotations = [], []
        for index in range(per_split):
            name = f"{split}_{index:02d}.jpg"
            write_scene(folder, name, hash((split, index)) % 1000, (160, 100))
            images.append({"id": index, "file_name": name, "width": 160, "height": 100})
            if index >= negatives.get(split, 0):
                annotations.append({"id": index + 1, "image_id": index, "category_id": 1, "bbox": [40, 30, 50, 20], "area": 1000, "iscrowd": 0})
        (folder / "_annotations.coco.json").write_text(json.dumps(
            {"images": images, "annotations": annotations, "categories": cats}))
    return tmp_path


def test_export_without_any_empty_image_blocks_and_names_the_remedy(tmp_path):
    report, made = prep.check_coco_export(coco_export(tmp_path))
    text = "\n".join(report.blocking)
    assert not report.ready and made == []
    assert "train has no image without a plate" in text and "valid has no image without a plate" in text
    assert "SIRAP_CANADA_SYNTH_NEGATIVES=1" in text
    assert report.per_split["train"] == dict(images=12, boxes=12, negatives=0)


def test_plate_free_images_are_added_to_the_export_only_for_the_shortfall(tmp_path):
    export = coco_export(tmp_path, negatives={"valid": 2})  # valid already has two real empty images
    report, made = prep.check_coco_export(export, add_plate_free=True)
    assert report.ready, report.summary()
    assert sorted(m.split("/")[0] for m in made) == ["train", "train"]  # two for train, none for valid
    assert report.per_split["train"]["negatives"] == 2 and report.per_split["valid"]["negatives"] == 2
    payload = json.loads((export / "train/_annotations.coco.json").read_text())
    new = [i for i in payload["images"] if "__noplate" in i["file_name"]]
    assert len(new) == 2 and all((export / "train" / i["file_name"]).is_file() for i in new)
    assert all(a["image_id"] not in {i["id"] for i in new} for a in payload["annotations"])
    assert len({i["id"] for i in payload["images"]}) == len(payload["images"])
    assert (export / "train/_annotations.coco.json.original").exists()
    again_report, again = prep.check_coco_export(export, add_plate_free=True)
    assert again == [] and again_report.ready  # running it again adds nothing


def test_painted_scene_has_no_plate_left_and_keeps_the_rest_of_the_picture(tmp_path):
    export = coco_export(tmp_path)
    source = np.asarray(Image.open(export / "train/train_00.jpg").convert("RGB")).astype(int)
    prep.add_plate_free_to_coco(export)
    painted = np.asarray(Image.open(export / "train/train_00__noplate.jpg").convert("RGB")).astype(int)
    assert painted.shape == source.shape
    outside = np.ones(source.shape[:2], bool)
    outside[20:60, 30:100] = False  # box 40,30,50,20 plus the margin the painter adds
    assert np.abs(painted - source)[outside].mean() < 12  # jpeg noise only
    assert np.abs(painted - source)[35:45, 50:80].mean() > 5  # the plate area was really replaced


def test_split_names_and_unusable_exports_are_reported_not_raised(tmp_path):
    report, _ = prep.check_coco_export(tmp_path / "nowhere")
    assert not report.ready and "COCO file" in report.blocking[0]
    cats = [{"id": 1, "name": "plate"}, {"id": 2, "name": "car"}]
    for split in ("train", "valid", "test"):
        write_coco(tmp_path / "two" / split, cats, [{"id": 1, "image_id": 0, "category_id": 1, "bbox": [1, 2, 3, 4]},
                                                   {"id": 2, "image_id": 1, "category_id": 2, "bbox": [1, 2, 3, 4]}])
    report, _ = prep.check_coco_export(tmp_path / "two")
    assert not report.ready and "one class" in report.blocking[0]


def test_notebook_checks_an_external_export_before_training_and_makes_negatives_by_default():
    sources, _ = notebook_cells()
    assert "ADD_PLATE_FREE_NEGATIVES = os.environ.get('SIRAP_CANADA_SYNTH_NEGATIVES','1') == '1'" in sources["usa-seed2-003"]
    check = sources["canada-training-inputs-check"]
    assert "prep.check_coco_export" in check and "add_plate_free=ADD_PLATE_FREE_NEGATIVES" in check


def test_vehicle_lookup_section_uses_the_app_module_and_only_the_test_plate_by_default():
    sources, order = notebook_cells()
    cell = sources["canada-vehicle-lookup-run"]
    assert order.index("canada-crop-ocr-run") < order.index("canada-vehicle-lookup-run")
    assert "from api.providers import canada_vehicle_api as vehicle_api" in cell
    assert "wanted = [vehicle_api.TEST_PLATE]" in cell
    assert "os.environ.get('SIRAP_CANADA_LOOKUP_READ_PLATES', '0') == '1'" in cell
    assert "(province, plate) in already" in cell  # a plate in the private table is never paid for twice
    assert "print(LOOKUP_ENV" not in cell and "ServiceOntario" not in "\n".join(sources.values())
