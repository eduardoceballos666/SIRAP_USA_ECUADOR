"""Read the printed Canadian province or territory name from a plate crop, separately from the serial.

The serial is read by the shared plate OCR. The jurisdiction is read here with the shared Tesseract views, from the
name that is printed on the plate (English or French, as plates spell it). Slogans, stickers and the plate design are
never evidence. A name read exactly in one view is enough. A near miss (an OCR slip such as ONTTARIO) needs the same
province in two different views and a clear margin over every other province, and anything unclear is left unread.
"""
import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher

import cv2
import numpy as np

from src.countries import CANADA_JURISDICTIONS
from src.usa_jurisdiction import _band_view, _observe, read_printed_jurisdiction

FRENCH_NAMES = {
    "BC": "Colombie-Britannique", "NB": "Nouveau-Brunswick", "NL": "Terre-Neuve-et-Labrador",
    "NS": "Nouvelle-Écosse", "NT": "Territoires du Nord-Ouest", "PE": "Île-du-Prince-Édouard",
}
# Every spelling a plate can print for its issuer. Newfoundland and Labrador prints "&" instead of "and", which the OCR
# drops, so both forms are listed; "Newfoundland" alone is also printed.
PRINTED_NAMES = {
    "AB": ("Alberta",),
    "BC": ("British Columbia", "Colombie-Britannique"),
    "MB": ("Manitoba",),
    "NB": ("New Brunswick", "Nouveau-Brunswick"),
    "NL": ("Newfoundland and Labrador", "Newfoundland Labrador", "Newfoundland", "Terre-Neuve-et-Labrador",
           "Terre-Neuve-Labrador"),
    "NS": ("Nova Scotia", "Nouvelle-Écosse"),
    "NT": ("Northwest Territories", "Territoires du Nord-Ouest"),
    "NU": ("Nunavut",),
    "ON": ("Ontario",),
    "PE": ("Prince Edward Island", "Île-du-Prince-Édouard"),
    "QC": ("Québec", "Quebec"),
    "SK": ("Saskatchewan",),
    "YT": ("Yukon",),
}
# Printed abbreviations: the Canada Post codes and the three older ones that plates and tags still print.
ABBREVIATIONS = {**{code: code for code in CANADA_JURISDICTIONS}, "ONT": "ON", "NWT": "NT", "PEI": "PE"}
FUZZY_MIN_LENGTH = 6  # shorter names (Yukon) are only accepted when they are read exactly
FUZZY_SIMILARITY_MIN = 0.84
FUZZY_MARGIN_MIN = 0.08
WORD_CONFIDENCE_MIN = 30
ABBREVIATION_CONFIDENCE_MIN = 70
MAX_CROP_SIDE = 640
MIDDLE_BANDS = ((.35, .65), (.50, .80))  # Nunavut and Northwest Territories print the name below the serial

assert set(PRINTED_NAMES) == set(CANADA_JURISDICTIONS)


def _letters(text):
    return re.sub("[^A-Z]", "", unicodedata.normalize("NFKD", text.upper()))


_SPELLINGS = {code: sorted({_letters(name) for name in names}) for code, names in PRINTED_NAMES.items()}
_MAX_WORDS = 5


def _name_matches(observations):
    """Return ({code: [(view, confidence)]} read exactly, {code: [(view, confidence, similarity)]} nearly)."""
    exact, near = defaultdict(list), defaultdict(list)
    for observation in observations:
        pairs = [(_letters(word), confidence) for word, confidence in zip(observation["words"], observation["confidences"])]
        pairs = [(token, confidence) for token, confidence in pairs if token]
        tokens = [token for token, _ in pairs]
        view = observation["view"]
        for code, spellings in _SPELLINGS.items():
            for spelling in spellings:
                for start in range(len(tokens)):
                    for end in range(start + 1, min(len(tokens), start + _MAX_WORDS) + 1):
                        confidence = min(confidence for _, confidence in pairs[start:end])
                        if confidence < WORD_CONFIDENCE_MIN:
                            continue
                        joined = "".join(tokens[start:end])
                        # The name must be printed as whole words, or glued into a longer token (FAQUEBEC) when the
                        # name is long enough to be unmistakable; the smallest window is used, so no neighbour is absorbed.
                        if joined == spelling or (
                                len(spelling) >= FUZZY_MIN_LENGTH and spelling in joined
                                and spelling not in joined[len(tokens[start]):] and spelling not in joined[:-len(tokens[end - 1])]):
                            exact[code].append((view, confidence))
                        elif len(spelling) >= FUZZY_MIN_LENGTH and abs(len(joined) - len(spelling)) <= 2:
                            similarity = SequenceMatcher(None, joined, spelling).ratio()
                            if similarity >= FUZZY_SIMILARITY_MIN:
                                near[code].append((view, confidence, similarity))
    return exact, near


def _result(code, source, score, confidence):
    return dict(code=code, name=CANADA_JURISDICTIONS[code], source=source, score=float(score), confidence=float(confidence))


def select_canada_evidence(observations):
    exact, near = _name_matches(observations)
    if len(exact) > 1:
        return None, "conflicting_state_names"
    if exact:
        code, matches = next(iter(exact.items()))
        source, confidence = max(matches, key=lambda item: item[1])
        return _result(code, source, 1.0, confidence), "name_read"
    agreed = {code: rows for code, rows in near.items() if len({view for view, _, _ in rows}) >= 2}
    if agreed:
        ranked = sorted(((max(score for _, _, score in rows), code) for code, rows in agreed.items()), reverse=True)
        if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < FUZZY_MARGIN_MIN:
            return None, "conflicting_state_names"
        score, code = ranked[0]
        source, confidence, _ = max(agreed[code], key=lambda item: (item[2], item[1]))
        return _result(code, source, score, confidence), "name_read"
    abbreviations = defaultdict(list)
    for observation in observations:
        tokens = [_letters(word) for word in observation["words"]]
        confidences = observation["confidences"]
        view = observation["view"]
        if len(tokens) == 1 and view.startswith("header_") and confidences[0] >= ABBREVIATION_CONFIDENCE_MIN:
            if tokens[0] in ABBREVIATIONS:
                abbreviations[ABBREVIATIONS[tokens[0]]].append((view, confidences[0]))
    repeated = {code: rows for code, rows in abbreviations.items() if len({view for view, _ in rows}) >= 2}
    if len(repeated) != 1:
        return None, "state_not_read"
    code, matches = next(iter(repeated.items()))
    source, confidence = max(matches, key=lambda item: item[1])
    return _result(code, source, 1.0, confidence), "repeated_code_read"


def _limit_size(crop_rgb):
    """The shared views enlarge every crop at least twice, so a photograph of several megapixels makes Tesseract run
    out of its time limit and nothing is read. Reduce it first; a detector crop is far smaller and is not changed."""
    image = np.asarray(crop_rgb)
    if image.ndim == 3 and image.size and max(image.shape[:2]) > MAX_CROP_SIDE:
        scale = MAX_CROP_SIDE / max(image.shape[:2])
        return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return image


def read_canada_jurisdiction(crop_rgb):
    crop_rgb = _limit_size(crop_rgb)
    result = read_printed_jurisdiction(crop_rgb, select_canada_evidence)
    if result["jurisdiction_status"] != "state_not_read":
        return result
    # Nothing in the header or the footer: look at the middle of the plate too, where the bear-shaped Nunavut and
    # Northwest Territories plates print the name. It runs only for plates the first passes could not read.
    image = np.asarray(crop_rgb)
    if image.ndim != 3 or image.shape[2] < 3 or image.size == 0:
        return result
    gray = cv2.cvtColor(image[:, :, :3], cv2.COLOR_RGB2GRAY)
    observations = list(result["jurisdiction_evidence"]) + _observe([
        (f"middle_{band_index}_{kind}_psm{psm}", _band_view(gray, top, bottom, kind), psm, "")
        for band_index, (top, bottom) in enumerate(MIDDLE_BANDS) for kind in ("gray", "otsu") for psm in (7, 11)])
    selected, status = select_canada_evidence(observations)
    result.update(jurisdiction_status=status, jurisdiction_evidence=observations,
                  jurisdiction_raw_ocr=" | ".join(f"{v['view']}: {v['text']}" for v in observations if v["text"]))
    if selected:
        result.update(jurisdiction_name=selected["name"], jurisdiction_abbreviation=selected["code"],
                      jurisdiction_ocr_source=selected["source"], jurisdiction_match_score=float(selected["score"]),
                      tesseract_confidence_mean=float(selected["confidence"]))
    return result
