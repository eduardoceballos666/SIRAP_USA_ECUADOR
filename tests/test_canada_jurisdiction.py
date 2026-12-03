"""The Canadian province or territory is read from what the plate prints (name, slogan, abbreviation), apart from the serial."""
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from src import canada_jurisdiction as jurisdiction
from src.canada_jurisdiction import PRINTED_NAMES, PRINTED_SLOGANS, read_canada_jurisdiction, select_canada_evidence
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


def test_words_that_are_not_a_name_or_a_whole_slogan_are_never_read_as_one():
    for words in (["TEXAS"], ["YOURS"], ["YOURS", "DISCOVER"], ["KEEP", "IT"], ["A", "PLACE", "T"], ["WILD", "ROSE"],
                  ["BEAUTIFUL"], ["FRIENDLY"], ["EXPLORE", "CANADA", "S", "ARCTIC"], ["NORTHWEST"], ["EDWARD"],
                  ["NOVA"], ["TORONTO"], ["SASKATOON"], ["MONTREAL"]):
        assert select_canada_evidence([header(words), header(words, 1)])[0] is None, words
    assert select_canada_evidence([view(["ONTARIO"], confidence=20)]) == (None, "state_not_read")


def test_a_whole_slogan_that_only_one_province_prints_names_it():
    assert set(PRINTED_SLOGANS) < set(CANADA_JURISDICTIONS)
    for code, slogans in PRINTED_SLOGANS.items():
        for slogan in slogans:
            selected, status = select_canada_evidence([view(slogan.replace("'", " ").split())])
            holds_the_name = any(name.upper() in slogan.upper() for name in PRINTED_NAMES[code])  # Friendly Manitoba
            assert (selected["code"], status) == (code, "name_read" if holds_the_name else "slogan_read"), slogan
    # read whole, a slogan is enough even glued into one word that Tesseract was unsure of
    assert select_canada_evidence([view(["CANADASOCEANPLAYGROUND"], confidence=0)])[0]["code"] == "NS"
    assert select_canada_evidence([view(["GSEERR", "KEEP", "IT", "BEAUTIFUL"], confidence=0)])[0]["code"] == "ON"
    # the name wins its own slogan, and a slogan of one province beside the name of another reads nothing
    assert select_canada_evidence([view(["ONTARIO"]), view(["YOURS", "TO", "DISCOVER"], "lower_band")])[1] == "name_read"
    assert select_canada_evidence([view(["QUEBEC"]), view(["YOURS", "TO", "DISCOVER"], "lower_band")]) == (
        None, "conflicting_state_names")


def test_a_name_in_words_tesseract_is_unsure_of_needs_two_views():
    unsure = [header(["RUNDGMANITOBA"], 2, confidence=2), header(["RUNMANITOBA"], 1, confidence=2)]
    assert select_canada_evidence(unsure[:1])[0] is None
    assert select_canada_evidence(unsure[:1] * 2)[0] is None  # the same view twice is still one view
    selected, status = select_canada_evidence(unsure)
    assert (selected["code"], status, selected["score"]) == ("MB", "name_read", 1.0)


def test_a_name_with_stray_letters_around_it_is_a_near_miss_that_needs_two_views():
    assert select_canada_evidence([header(["CYNTARIO"])])[0] is None
    selected, status = select_canada_evidence([header(["CYNTARIO"]), header(["YNTARIO"], 1)])
    assert (selected["code"], status) == ("ON", "name_read") and selected["score"] < 1
    # five letters of the name in one word are not enough, however many views agree
    assert select_canada_evidence([header(["QTARIOQ"]), header(["QTARIOQ"], 1)])[0] is None


def test_a_long_name_whose_end_or_start_is_hidden_is_read_from_twelve_letters():
    assert select_canada_evidence([view(["NORTHWEST", "TERA", "CREDIT", "CARL"])])[0]["code"] == "NT"
    assert select_canada_evidence([view(["LT", "EDWARD", "ISLAND"])])[0]["code"] == "PE"
    assert select_canada_evidence([view(["BRITISH", "COLUM"])])[0]["code"] == "BC"
    assert select_canada_evidence([view(["NORTHWEST", "TE"])])[0] is None  # eleven letters are not enough


def test_printed_abbreviations_need_two_header_views_and_never_come_from_a_single_word_in_the_body():
    for token, code in (("ONT", "ON"), ("NWT", "NT"), ("PEI", "PE"), ("BC", "BC"), ("NU", "NU")):
        assert select_canada_evidence([header([token], 0), header([token], 1)]) == (
            dict(code=code, name=CANADA_JURISDICTIONS[code], source="header_0_gray_psm7", score=1.0, confidence=93.0),
            "repeated_code_read")
        assert select_canada_evidence([header([token])])[0] is None
        assert select_canada_evidence([view([token]), view([token], "lower_band")])[0] is None
    assert select_canada_evidence([header(["ON"]), header(["ON"], 1), header(["BC"], 2), header(["BC"], 3)])[0] is None
    assert select_canada_evidence([header(["ON"], confidence=60), header(["ON"], 1, confidence=60)])[0] is None


def test_a_three_letter_abbreviation_may_stand_beside_other_words_in_the_header():
    selected, status = select_canada_evidence([header(["ONT", "1968"]), header(["Y", "ONT", "FMEBE"], 1)])
    assert (selected["code"], status) == ("ON", "repeated_code_read")
    assert select_canada_evidence([header(["ON", "1968"]), header(["ON", "1968"], 1)])[0] is None  # two letters must stand alone
    assert select_canada_evidence([header(["ONT", "FER"], confidence=40), header(["ONT"], 1, confidence=40)])[0] is None
    assert select_canada_evidence([view(["ONT", "FER"]), view(["ONT", "MR"], "lower_band")])[0] is None


BEAR_PLATES = json.loads((Path(__file__).parent / "fixtures" / "canada_bear_plate_readings.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("plate_readings", BEAR_PLATES["plates"], ids=lambda plate: plate["name"])
def test_polar_bear_plates_are_told_apart_by_their_name_never_by_the_shared_slogan(plate_readings):
    """Readings recorded from photographs of real plates: Explore Canada's Arctic is on all of them, so only the name
    decides. The tilted Nunavut plate, whose name Tesseract could not read, stays unread rather than guessed."""
    selected, status = select_canada_evidence(plate_readings["observations"])
    assert (selected or {}).get("code", "") == plate_readings["expected"], status
    without_name = [dict(observation, words=[w for w in observation["words"] if not w.startswith(("NUN", "NOR"))])
                    for observation in plate_readings["observations"]]
    assert select_canada_evidence(without_name)[0] is None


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


def bear_plate(name, slogan="EXPLORE CANADA'S ARCTIC", serial="C1552N", size=(640, 360)):
    """The polar-bear layout: the shared slogan above the serial and the territory's name below it."""
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    width, height = size
    draw.text((width // 2, int(height * .06)), slogan, fill=(20, 60, 160), anchor="ma", font=ImageFont.load_default(size=34))
    draw.text((width // 2, int(height * .45)), serial, fill=(20, 60, 160), anchor="mm", font=ImageFont.load_default(size=int(height * .36)))
    draw.text((width // 2, int(height * .74)), name, fill=(20, 60, 160), anchor="ma", font=ImageFont.load_default(size=34))
    return np.asarray(image)


@needs_tesseract
@pytest.mark.parametrize("name,code", [("NUNAVUT", "NU"), ("NORTHWEST TERRITORIES", "NT"), ("", "")])
def test_a_polar_bear_plate_is_read_from_the_name_below_the_serial(name, code):
    result = read_canada_jurisdiction(bear_plate(name))
    assert result["jurisdiction_abbreviation"] == code, result["jurisdiction_raw_ocr"]
    assert result["jurisdiction_status"] == ("name_read" if code else "state_not_read")


@needs_tesseract
@pytest.mark.parametrize("slogan,code", [("YOURS TO DISCOVER", "ON"), ("JE ME SOUVIENS", "QC"), ("WILD ROSE COUNTRY", "AB")])
def test_a_plate_with_only_its_slogan_printed_is_read_from_the_slogan(slogan, code):
    result = read_canada_jurisdiction(plate(slogan, name_at=.84))
    assert (result["jurisdiction_abbreviation"], result["jurisdiction_status"]) == (code, "slogan_read"), result["jurisdiction_raw_ocr"]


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
