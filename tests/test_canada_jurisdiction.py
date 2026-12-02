"""The Canadian province or territory is read from the printed name, apart from the serial."""
import shutil

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from src import canada_jurisdiction as jurisdiction
from src.canada_jurisdiction import PRINTED_NAMES, read_canada_jurisdiction, select_canada_evidence
from src.countries import CANADA_JURISDICTIONS


def view(words, name="full_plate", confidence=93):
    return dict(view=name, words=list(words), confidences=[confidence] * len(words))


def header(words, index=0, confidence=93):
    return view(words, f"header_{index}_gray_psm7", confidence)


def test_every_province_and_territory_is_read_from_every_printed_spelling():
    assert set(PRINTED_NAMES) == set(CANADA_JURISDICTIONS) and len(PRINTED_NAMES) == 13
    for code, names in PRINTED_NAMES.items():
        for name in names:
            selected, status = select_canada_evidence([view(name.replace("-", " ").split())])
            assert (selected["code"], status) == (code, "name_read"), name
            assert selected["name"] == CANADA_JURISDICTIONS[code] and selected["score"] == 1.0


def test_newfoundland_and_labrador_is_read_with_an_ampersand_that_the_ocr_drops():
    assert select_canada_evidence([view(["NEWFOUNDLAND", "LABRADOR"])])[0]["code"] == "NL"
    assert select_canada_evidence([view(["Newfoundland", "and", "Labrador"])])[0]["code"] == "NL"
    assert select_canada_evidence([view(["TERRE", "NEUVE", "ET", "LABRADOR"])])[0]["code"] == "NL"


def test_a_name_may_be_glued_to_other_text_but_a_short_name_must_stand_alone():
    assert select_canada_evidence([view(["FAQUEBEC"])])[0]["code"] == "QC"
    assert select_canada_evidence([view(["IN", "TERREBONNES", "ALBERTAFOUR"])])[0]["code"] == "AB"
    assert select_canada_evidence([view(["XYUKONX"])])[0] is None
    assert select_canada_evidence([view(["YUKON"])])[0]["code"] == "YT"


def test_an_ocr_slip_needs_two_views_that_agree_and_a_unique_province():
    slip, other_slip = header(["ONTTARIO"], 0), header(["ONTARIQ"], 1)
    assert select_canada_evidence([slip])[0] is None  # one view is not enough for a near miss
    assert select_canada_evidence([slip, slip])[0] is None  # nor is the same view twice
    selected, status = select_canada_evidence([slip, other_slip])
    assert (selected["code"], status) == ("ON", "name_read") and 0.84 <= selected["score"] < 1
    assert select_canada_evidence([header(["MANITOBA"]), header(["MANITOBA"], 1)])[0]["score"] == 1.0
    # near misses of two different provinces, or of one province and an exact name of another, never choose
    assert select_canada_evidence([header(["ONTTARIO"]), header(["ONTARIQ"], 1), header(["MANITOBA"], 2)])[0]["code"] == "MB"
    assert select_canada_evidence([view(["QUEBEC"]), view(["ONTARIO"], "upper_band")]) == (None, "conflicting_state_names")


def test_words_that_are_not_a_name_are_never_read_as_one():
    for words in (["TEXAS"], ["YOURS", "TO", "DISCOVER"], ["WILD", "ROSE", "COUNTRY"], ["JE", "ME", "SOUVIENS"],
                  ["BEAUTIFUL"], ["CANADA", "S", "OCEAN", "PLAYGROUND"], ["EXPLORE", "CANADA", "S", "ARCTIC"],
                  ["NOVA"], ["TORONTO"], ["SASKATOON"], ["MONTREAL"]):
        assert select_canada_evidence([header(words), header(words, 1)])[0] is None, words
    assert select_canada_evidence([view(["ONTARIO"], confidence=20)]) == (None, "state_not_read")


def test_printed_abbreviations_need_two_header_views_and_never_come_from_a_single_word_in_the_body():
    for token, code in (("ONT", "ON"), ("NWT", "NT"), ("PEI", "PE"), ("BC", "BC"), ("NU", "NU")):
        assert select_canada_evidence([header([token], 0), header([token], 1)]) == (
            dict(code=code, name=CANADA_JURISDICTIONS[code], source="header_0_gray_psm7", score=1.0, confidence=93.0),
            "repeated_code_read")
        assert select_canada_evidence([header([token])])[0] is None
        assert select_canada_evidence([view([token]), view([token], "lower_band")])[0] is None
    assert select_canada_evidence([header(["ON"]), header(["ON"], 1), header(["BC"], 2), header(["BC"], 3)])[0] is None
    assert select_canada_evidence([header(["ON"], confidence=60), header(["ON"], 1, confidence=60)])[0] is None


needs_tesseract = pytest.mark.skipif(not shutil.which("tesseract"), reason="the tesseract executable is not installed")


def plate(name, serial="ABCD 123", name_at=0.08, size=(640, 320)):
    """A white plate with the printed name and a large serial, drawn with the font that ships with Pillow."""
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    width, height = size
    name_size = int(min(height * .15, width * .95 / max(1, len(name)) / .62))  # long names must fit the plate
    draw.text((width // 2, int(height * name_at)), name, fill=(20, 40, 120), anchor="ma", font=ImageFont.load_default(size=name_size))
    draw.text((width // 2, int(height * .58)), serial, fill=(20, 40, 120), anchor="mm", font=ImageFont.load_default(size=int(height * .38)))
    return np.asarray(image)


@needs_tesseract
@pytest.mark.parametrize("code", sorted(CANADA_JURISDICTIONS))
def test_a_printed_name_is_read_from_a_plate_image_for_every_province(code):
    name = next(name for name in PRINTED_NAMES[code] if name.isascii()).upper()  # the font has no accents
    result = read_canada_jurisdiction(plate(name))
    assert (result["jurisdiction_abbreviation"], result["jurisdiction_status"]) == (code, "name_read"), result["jurisdiction_raw_ocr"]
    assert result["jurisdiction_name"] == CANADA_JURISDICTIONS[code]


@needs_tesseract
def test_the_name_in_the_middle_of_the_plate_is_found_by_the_extra_pass(monkeypatch):
    unread = dict(jurisdiction_name="", jurisdiction_abbreviation="", jurisdiction_raw_ocr="", jurisdiction_ocr_source="",
                  jurisdiction_match_score=0.0, tesseract_confidence_mean=0.0, jurisdiction_status="state_not_read",
                  jurisdiction_evidence=[])
    monkeypatch.setattr(jurisdiction, "read_printed_jurisdiction", lambda crop, select: dict(unread))
    image = Image.new("RGB", (640, 320), "white")
    ImageDraw.Draw(image).text((320, 160), "NUNAVUT", fill=(20, 40, 120), anchor="mm", font=ImageFont.load_default(size=56))
    result = read_canada_jurisdiction(np.asarray(image))
    assert (result["jurisdiction_abbreviation"], result["jurisdiction_status"]) == ("NU", "name_read"), result["jurisdiction_raw_ocr"]
    assert result["jurisdiction_ocr_source"].startswith("middle_")


@needs_tesseract
def test_a_plate_with_no_printed_name_stays_unread_and_a_huge_photo_is_still_read():
    blank = read_canada_jurisdiction(plate("", serial="ABCD 123"))
    assert (blank["jurisdiction_abbreviation"], blank["jurisdiction_status"]) == ("", "state_not_read")
    huge = Image.fromarray(plate("ONTARIO")).resize((4800, 2400), Image.BICUBIC)
    assert read_canada_jurisdiction(np.asarray(huge))["jurisdiction_abbreviation"] == "ON"


def test_oversized_crops_are_reduced_and_small_ones_are_not_touched():
    small = np.zeros((200, 300, 3), np.uint8)
    assert jurisdiction._limit_size(small) is small or np.array_equal(jurisdiction._limit_size(small), small)
    big = jurisdiction._limit_size(np.zeros((2592, 5187, 3), np.uint8))
    assert max(big.shape[:2]) == jurisdiction.MAX_CROP_SIDE and abs(big.shape[1] / big.shape[0] - 5187 / 2592) < .02
    assert read_canada_jurisdiction(np.zeros((0, 0, 3), np.uint8))["jurisdiction_status"] == "state_not_read" if shutil.which("tesseract") else True
