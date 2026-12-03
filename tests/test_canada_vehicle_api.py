"""Canadian vehicle details from RegCheck (CheckCanada) or CarsXE (plate decoder), with fake answers only."""
import json

import pytest

from api.providers import canada_vehicle_api as api
from api.routers import recognition

CONFIG = {"vehicle_lookup": {"enabled": True, "providers": ["regcheck", "carsxe"]}}
BOTH = {"SIRAP_REGCHECK_USERNAME": "user-secret", "SIRAP_CARSXE_API_KEY": "key-secret"}

# Shaped like RegCheck's documented CheckCanada answer for its test plate CKST441 (ON): the VIN and the description
# are the documented ones, the other values are filled in for the test.
REGCHECK_FOUND = """<?xml version="1.0" encoding="utf-8"?>
<Vehicle xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns="http://regcheck.org.uk">
  <vehicleJson>{json}</vehicleJson>
  <vehicleData><Description>Volkswagen Jetta</Description></vehicleData>
</Vehicle>""".replace("{json}", json.dumps({
    "Description": "Volkswagen Jetta", "RegistrationYear": "2019",
    "CarMake": {"CurrentTextValue": "Volkswagen"}, "CarModel": {"CurrentTextValue": "Jetta"},
    "MakeDescription": {"CurrentTextValue": "Volkswagen"}, "ModelDescription": {"CurrentTextValue": "Jetta"},
    "Body": "Sedan", "Transmission": "Automatic", "Drive": "FWD", "Trim": "Comfortline", "VIN": "3VWE57BU5KM219002",
    "Engine": "1.4L L4", "Fuel": "Gasoline", "ImageUrl": "https://example.invalid/image.jpg"}).replace("&", "&amp;").replace("<", "&lt;"))
CARSXE_FOUND = json.dumps({"success": True, "input": {"plate": "CKST441", "state": "ON", "country": "CA"},
                           "description": "2019 Volkswagen Jetta", "make": "Volkswagen", "model": "Jetta", "year": "2019",
                           "vin": "3vwe57bu5km219002", "body_style": "Sedan", "transmission": "8-Speed Automatic",
                           "fuel_type": "Gasoline", "drive_type": "FWD", "engine": "1.4L L4 DOHC 16V", "trim": "Comfortline"})


@pytest.fixture(autouse=True)
def fresh_cache():
    api.clear_cache()
    yield
    api.clear_cache()


class FakeHttp:
    def __init__(self, answers):
        self.answers, self.calls = dict(answers), []

    def __call__(self, url, params, timeout):
        self.calls.append((url, dict(params)))
        answer = self.answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_regcheck_answer_is_read_into_the_fields_the_interface_shows():
    fields = api.parse_regcheck(REGCHECK_FOUND)
    assert fields == {"marca": "Volkswagen", "modelo": "Jetta", "anio": "2019", "version": "Comfortline",
                      "vin": "3VWE57BU5KM219002", "carroceria": "Sedan", "transmision": "Automatic",
                      "combustible": "Gasoline", "traccion": "FWD", "motor": "1.4L L4", "descripcion": "Volkswagen Jetta"}
    assert api.parse_regcheck("<Vehicle xmlns='http://regcheck.org.uk'><vehicleJson></vehicleJson></Vehicle>") == {}
    assert api.parse_regcheck("not xml") == {}


def test_carsxe_answer_is_read_and_only_a_success_counts():
    fields = api.parse_carsxe(json.loads(CARSXE_FOUND))
    assert fields["marca"] == "Volkswagen" and fields["vin"] == "3VWE57BU5KM219002" and fields["traccion"] == "FWD"
    assert api.parse_carsxe({"success": False, "message": "No data found for this plate", "make": "X"}) == {}


def test_regcheck_is_asked_first_with_plate_province_and_username():
    http = FakeHttp({api.REGCHECK_URL: (200, REGCHECK_FOUND)})
    record = api.lookup("ckst-441", "on", CONFIG, env=BOTH, fetch=http)
    assert (record["lookup_status"], record["provider"]) == ("found", "regcheck")
    assert http.calls == [(api.REGCHECK_URL, {"RegistrationNumber": "CKST441", "state": "ON", "username": "user-secret"})]
    assert api.vehicle_fields(record)["modelo"] == "Jetta"


def test_carsxe_is_asked_when_regcheck_finds_nothing_or_refuses():
    for regcheck in ((500, "No vehicle found"), (500, "Invalid username"), (500, "Out of credit"), OSError("down")):
        api.clear_cache()
        http = FakeHttp({api.REGCHECK_URL: regcheck, api.CARSXE_URL: (200, CARSXE_FOUND)})
        record = api.lookup("CKST441", "ON", CONFIG, env=BOTH, fetch=http)
        assert (record["lookup_status"], record["provider"]) == ("found", "carsxe"), regcheck
        assert http.calls[1] == (api.CARSXE_URL, {"key": "key-secret", "plate": "CKST441", "state": "ON", "country": "CA"})
        assert [attempt["provider"] for attempt in record["attempts"]] == ["regcheck", "carsxe"]


def test_failures_are_named_and_a_refusal_outranks_not_found():
    http = FakeHttp({api.REGCHECK_URL: (500, "Out of credit"),
                     api.CARSXE_URL: (404, json.dumps({"success": False, "message": "No data found for this plate"}))})
    record = api.lookup("CKST441", "ON", CONFIG, env=BOTH, fetch=http)
    assert record["lookup_status"] == "no_credit" and api.vehicle_fields(record) == {}
    assert [a["status"] for a in record["attempts"]] == ["no_credit", "not_found"]
    api.clear_cache()
    only_carsxe = {"SIRAP_CARSXE_API_KEY": "key-secret"}
    for status, expected in ((401, "access_denied"), (429, "rate_limited"), (404, "not_found"), (503, "http_503")):
        api.clear_cache()
        http = FakeHttp({api.CARSXE_URL: (status, json.dumps({"success": False}))})
        assert api.lookup("CKST441", "ON", CONFIG, env=only_carsxe, fetch=http)["lookup_status"] == expected


def test_without_credentials_or_switched_off_nothing_is_sent():
    http = FakeHttp({})
    assert api.lookup("CKST441", "ON", CONFIG, env={}, fetch=http)["lookup_status"] == "not_configured"
    off = {"vehicle_lookup": {"enabled": False, "providers": ["regcheck"]}}
    assert api.lookup("CKST441", "ON", off, env=BOTH, fetch=http)["lookup_status"] == "not_configured"
    assert api.lookup("CKST441", "XX", CONFIG, env=BOTH, fetch=http)["lookup_status"] == "invalid_input"
    assert api.lookup("--", "ON", CONFIG, env=BOTH, fetch=http)["lookup_status"] == "invalid_input"
    assert http.calls == []
    assert api.usable_providers(CONFIG, {"REGCHECK_USERNAME": "u"}) == ["regcheck"]  # the short names work too


def test_a_plate_read_again_is_not_paid_again_and_credentials_never_leave_in_the_record():
    http = FakeHttp({api.REGCHECK_URL: (200, REGCHECK_FOUND)})
    now = [1000.0]
    first = api.lookup("CKST441", "ON", CONFIG, env=BOTH, fetch=http, clock=lambda: now[0])
    now[0] += 3600
    again = api.lookup("CKST441", "ON", CONFIG, env=BOTH, fetch=http, clock=lambda: now[0])
    assert len(http.calls) == 1 and again == first
    now[0] += api.CACHE_SECONDS_FOUND + 1
    api.lookup("CKST441", "ON", CONFIG, env=BOTH, fetch=http, clock=lambda: now[0])
    assert len(http.calls) == 2
    assert "secret" not in json.dumps(first)


def test_the_operator_s_local_record_wins_and_the_service_fills_the_rest(monkeypatch):
    stored = {}
    monkeypatch.setattr(recognition, "_store_lookup", lambda request_id, value: stored.update({request_id: value}))
    monkeypatch.setattr(recognition, "get_config", lambda country: CONFIG)
    found = {"lookup_status": "found", "provider": "carsxe", "attempts": [],
             "fields": {"marca": "Volkswagen", "modelo": "Jetta", "vin": "3VWE57BU5KM219002"}}
    monkeypatch.setattr(recognition.canada_vehicle_api, "lookup", lambda *args, **kwargs: found)
    base = {"placa": "CKST441", "vehiculo": {"marca": "VW (registro local)", "modelo": ""},
            "fuentes": {"local": "encontrado"}}
    recognition._load_ca_vehicle_details("r1", "CKST441", "ON", base)
    result = stored["r1"]
    assert result["estado"] == "completado"
    assert result["vehiculo"] == {"marca": "VW (registro local)", "modelo": "Jetta", "vin": "3VWE57BU5KM219002"}
    assert result["fuentes"] == {"local": "encontrado", "externa": "encontrado", "proveedor": "carsxe"}
