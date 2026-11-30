"""Read printed Canadian province or territory names using the shared Tesseract views."""
import re
import unicodedata
from collections import defaultdict

from src.countries import CANADA_JURISDICTIONS
from src.usa_jurisdiction import read_printed_jurisdiction

FRENCH_NAMES = {
    "BC": "Colombie-Britannique", "NB": "Nouveau-Brunswick", "NL": "Terre-Neuve-et-Labrador",
    "NS": "Nouvelle-Écosse", "NT": "Territoires du Nord-Ouest", "PE": "Île-du-Prince-Édouard",
}


def _letters(text):
    return re.sub("[^A-Z]", "", unicodedata.normalize("NFKD", text.upper()))


def select_canada_evidence(observations):
    names = defaultdict(list)
    abbreviations = defaultdict(list)
    for observation in observations:
        tokens = [_letters(word) for word in observation["words"]]
        confidences = observation["confidences"]
        view = observation["view"]
        if len(tokens) == 1 and view.startswith("header_") and confidences[0] >= 70:
            if tokens[0] in CANADA_JURISDICTIONS:
                abbreviations[tokens[0]].append((view, confidences[0]))
        for code, name in CANADA_JURISDICTIONS.items():
            # A printed name must occupy whole OCR tokens. Ignore slogans and vehicle location.
            spellings = {_letters(name), _letters(FRENCH_NAMES.get(code, name))}
            for start in range(len(tokens)):
                for end in range(start + 1, min(len(tokens), start + 5) + 1):
                    confidence = min(confidences[start:end])
                    if confidence >= 30 and "".join(tokens[start:end]) in spellings:
                        names[code].append((view, confidence))
    if len(names) > 1:
        return None, "conflicting_state_names"
    if names:
        code, matches = next(iter(names.items()))
        status = "name_read"
    else:
        repeated = {code: rows for code, rows in abbreviations.items() if len({v for v, _ in rows}) >= 2}
        if len(repeated) != 1:
            return None, "state_not_read"
        code, matches = next(iter(repeated.items()))
        status = "repeated_code_read"
    source, confidence = max(matches, key=lambda item: item[1])
    return dict(code=code, name=CANADA_JURISDICTIONS[code], source=source, score=1.0,
                confidence=float(confidence)), status


def read_canada_jurisdiction(crop_rgb):
    return read_printed_jurisdiction(crop_rgb, select_canada_evidence)
