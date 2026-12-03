"""Canadian profile tests use a temporary registry and synthetic model outputs."""
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import numpy as np
from PIL import Image
import pytest

from api import deps, main
from api.recognition_evidence import EvidenceStore
from api.routers import admin, auth, recognition, reports
from api.security import set_password
from src.canada_jurisdiction import select_canada_evidence
from src.canada_pipeline import build_canada_pipeline
from src.countries import CANADA_JURISDICTIONS
from src.model import Detection
from src.plate_identity import identity_from_key, normalize_identity
from src.usa_pipeline import USAPipeline


def test_canadian_keys_and_printed_jurisdictions():
    for code, name in CANADA_JURISDICTIONS.items():
        identity = normalize_identity("01I-OB8", "canada", code.lower())
        assert identity.key == f"CA:{code}:01IOB8"
        assert identity_from_key(identity.key) == identity
        obs = dict(view="full_plate", words=name.split(), confidences=[93] * len(name.split()))
        assert select_canada_evidence([obs])[0]["code"] == code
    assert len(CANADA_JURISDICTIONS) == 13
    with pytest.raises(ValueError):
        normalize_identity("DEMO123", "canada", "CA")  # California
    observed = lambda word: dict(view="full_plate", words=[word], confidences=[93])
    assert select_canada_evidence([observed("TEXAS")])[0] is None
    assert select_canada_evidence([observed("Québec"), observed("Ontario")])[0] is None
    assert select_canada_evidence([observed("Nouvelle-Écosse")])[0]["code"] == "NS"


def test_pipeline_shares_weights_and_uses_canadian_reader(monkeypatch):
    from src import canada_jurisdiction
    monkeypatch.setattr(canada_jurisdiction, "read_canada_jurisdiction", lambda crop: {
        "jurisdiction_abbreviation": "ON", "jurisdiction_name": "Ontario", "jurisdiction_status": "name_read"})
    det = SimpleNamespace(name="synthetic", is_model=True,
                          detect=lambda img, max_detections: [Detection((10, 10, 80, 40), .92)])
    reader = SimpleNamespace(read=lambda crop: ("01I-OB8", .98, .99), model_name="synthetic")
    shared = USAPipeline(det, reader)
    ca = build_canada_pipeline(shared)
    assert ca.detector is shared.detector and ca.reader is shared.reader
    reading = ca.recognize(np.zeros((100, 160, 3), np.uint8))
    assert (reading.country, reading.jurisdiction, reading.identity_key) == ("canada", "ON", "CA:ON:01IOB8")


def test_canada_app_session_registry_receipts_and_history(db, monkeypatch):
    from src.model import Recognition
    monkeypatch.setenv("SIRAP_DATA_GITHUB_TOKEN", "")
    monkeypatch.setenv("SIRAP_GITHUB_REQUIRED", "0")
    password = uuid4().hex
    db.add_user("test-operator", "Test operator", "ADMINISTRADOR")
    set_password(db, "test-operator", password)
    db.add_garita("Test gate", "Test location")
    for module in (main, deps, auth, admin, recognition, reports):
        monkeypatch.setattr(module, "get_store", lambda: db)
    for key in ("CA:ON:DEMO123", "CA:QC:DEMO123", "US:CA:DEMO123"):
        db.upsert_vehicle(key, "Demo", key, "Blue", "CAMION", "Test", "Test")
    db.set_authorization("CA:ON:DEMO123", "BLANCA", "Synthetic test")
    db.set_authorization("CA:QC:DEMO123", "RESTRINGIDA", "Synthetic test")
    evidence = EvidenceStore()
    monkeypatch.setattr(recognition, "evidence_store", evidence)
    def forbidden(*args):
        pytest.fail("Canadian flows called an external vehicle provider or opened a barrier")
    monkeypatch.setattr(recognition.usa_jdpower, "lookup", forbidden)
    # No RegCheck or CarsXE credential here, so no Canadian lookup may leave the server.
    for name in ("SIRAP_REGCHECK_USERNAME", "REGCHECK_USERNAME", "SIRAP_CARSXE_API_KEY", "CARSXE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(recognition.canada_vehicle_api, "default_fetch", forbidden)
    monkeypatch.setattr(recognition, "_query_sri", forbidden)
    monkeypatch.setattr(recognition, "get_barrier", lambda: SimpleNamespace(simulated=True, open=forbidden))
    detector = SimpleNamespace(is_model=True, name="test shared detector")
    def pipeline(country="ecuador"):
        code = "ON" if country == "canada" else "CA"
        key = normalize_identity("DEMO123", country, code).key if country != "ecuador" else "GBA-1234"
        reading = Recognition(plate="DEMO123", plate_raw="DEMO123", country=country, jurisdiction=code,
                              identity_key=key, det_confidence=.9, ocr_confidence=.99, box=(0, 0, 50, 30))
        return SimpleNamespace(detector=detector, reader=SimpleNamespace(model_name="test OCR"),
                               recognize_many=lambda image: [reading])
    for module in (main, recognition, reports):
        monkeypatch.setattr(module, "get_pipeline", pipeline)
    def login(client, country):
        response = client.post("/api/auth/login", json=dict(usuario="test-operator", password=password,
                               country=country, language="fr"))
        assert response.status_code == 200, response.text
        return {"Authorization": "Bearer " + response.json()["access_token"]}
    with TestClient(main.app) as client:
        ca = login(client, "canada")
        us = login(client, "usa")
        assert client.get("/api/auth/me", headers=ca).json()["country"] == "canada"
        assert client.get("/api/system?country=usa", headers=ca).status_code == 403
        system = client.get("/api/system", headers=ca).json()
        assert {p["code"] for p in system["countries"]} == {"ecuador", "usa", "canada"}
        assert system["automatic_access_enabled"] is False
        assert client.get("/api/health").json()["shared_detector"] is True
        model = client.get("/api/model/info", headers=ca).json()
        assert model["model_training_country"] == "usa" and model["country_validation_pending"]
        assert model["metricas"]["development"] is None
        base = dict(placa="DEMO123", country="canada", jurisdiction="ON")
        vehicles = client.get("/api/admin/vehiculos", headers=ca).json()
        assert {r["identity_key"] for r in vehicles} == {"CA:ON:DEMO123", "CA:QC:DEMO123"}
        verify = client.post("/api/plates/verify", json={**base, "jurisdiction": "QC"}, headers=ca)
        assert verify.json()["decision"]["resultado"] == "DENEGADO"
        started = client.post("/api/plates/vehicle-data", json=base, headers=ca).json()
        lookup = "/api/plates/vehicle-data/" + started["request_id"]
        assert client.get(lookup, headers=ca).json()["vehiculo"]["modelo"] == "CA:ON:DEMO123"
        assert client.get(lookup, headers=ca).json()["fuentes"]["externa"] == "sin_credenciales"
        assert client.get(lookup, headers=us).status_code == 404
        for i, color in enumerate(("red", "blue")):
            image = BytesIO()
            Image.new("RGB", (300, 200), color).save(image, format="PNG")
            response = client.post("/api/recognize", headers=ca, data=dict(country="canada", garita="Test gate",
                capture_session="test", frame_id=str(i)), files={"file": ("frame.png", image.getvalue(), "image/png")})
            assert response.status_code == 200, response.text
            result = response.json()
            assert result["recognition"]["temporal_confirmed"] == bool(i)
            assert result["decision"]["permite_apertura"] is False
        op = dict(country="canada", garita="Test gate", tipo_movimiento="ENTRADA", origen="DETECCION",
                  placa_final="DEMO123", jurisdiction="ON", evidence_id=result["recognition"]["evidence_id"])
        blocked = client.post("/api/operations", headers=ca, json=dict(op, accion="APERTURA_AUTOMATICA", operacion_id=str(uuid4())))
        assert blocked.status_code == 409
        cross = client.post("/api/operations", headers=us, json=dict(op, country="usa", placa_final=None,
                            jurisdiction=None, accion="SOLO_REGISTRO"))
        assert cross.status_code == 409
        saved = client.post("/api/operations", headers=ca, json=dict(op, accion="SOLO_REGISTRO"))
        assert saved.status_code == 201, saved.text
        history = client.get("/api/operations?jurisdiction=ON", headers=ca).json()
        assert len(history) == 1 and history[0]["identity_key"] == "CA:ON:DEMO123"
        assert client.get("/api/operations", headers=us).json() == []
        assert "CA:ON:DEMO123" in client.get("/api/operations/export.csv", headers=ca).text
        assert client.get("/api/dashboard", headers=ca).json()["kpis"]["ingresos"] == 1
