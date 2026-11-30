"""Bind the Canadian profile to the explicitly selected shared detector and OCR."""
import json

from src.usa_pipeline import selected_checkpoint
from src.utils import ROOT_DIR


def canada_selection():
    record = json.loads((ROOT_DIR / "models/canada/selected_checkpoint.json").read_text(encoding="utf-8"))
    shared = selected_checkpoint()
    fields = ("seed", "artifact_repository", "artifact_revision", "detector_sha256", "metadata_sha256",
              "ocr_sha256", "detector_threshold", "ocr_threshold")
    if any(record[key] != shared[key] for key in fields):
        raise ValueError("La selección canadiense difiere del modelo compartido configurado.")
    return record


def build_canada_pipeline(shared):
    canada_selection()
    return shared.for_country("canada")
