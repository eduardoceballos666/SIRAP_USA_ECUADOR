"""Vehicle details for Canadian plates from RegCheck (CheckCanada) or CarsXE (plate decoder).

Both are paid APIs that take the plate and the province or territory code (ON, SK, ...) and answer with the vehicle,
never its owner:

- RegCheck, ``GET https://www.regcheck.org.uk/api/reg.asmx/CheckCanada?RegistrationNumber=&state=&username=``
  answers XML whose ``vehicleJson`` holds Description, RegistrationYear, CarMake, CarModel, Body, Transmission, Fuel,
  Drive, Engine, Trim and VIN (https://www.matricula.co.pt/data/api-docs.aspx/canada; test plate CKST441, ON).
- CarsXE, ``GET https://api.carsxe.com/v2/platedecoder?key=&plate=&state=&country=CA`` answers JSON with make, model,
  year, vin, body_style, transmission, fuel_type, drive_type, engine and trim; a "no data" answer is not billed
  (https://carsxe.com/vehicle-plate-decoder).

The providers are tried in the order of ``vehicle_lookup.providers`` in ``config/countries/canada.yaml``; one without
its credential is skipped, and the next is tried when one finds nothing or refuses. Credentials come only from the
environment (Space secrets): ``SIRAP_REGCHECK_USERNAME`` and ``SIRAP_CARSXE_API_KEY`` (``REGCHECK_USERNAME`` and
``CARSXE_API_KEY`` also work). They are sent to the provider and nowhere else: never logged, never returned.

A found plate is cached for a week and anything else for ten minutes, so a truck read again at the gate does not
cost another credit. ``lookup`` never raises.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from typing import Callable, Mapping

from src.countries import CANADA_JURISDICTIONS
from src.utils import get_logger

logger = get_logger("sirap.api.canada_vehicle")

REGCHECK_URL = "https://www.regcheck.org.uk/api/reg.asmx/CheckCanada"
CARSXE_URL = "https://api.carsxe.com/v2/platedecoder"
TEST_PLATE = ("CKST441", "ON")  # the plate RegCheck's documentation gives for checking an account
TIMEOUT_SECONDS = 20
CACHE_SECONDS_FOUND = 7 * 24 * 3600
CACHE_SECONDS_OTHER = 10 * 60
CACHE_MAX_ENTRIES = 1000
CREDENTIALS = {
    "regcheck": ("SIRAP_REGCHECK_USERNAME", "REGCHECK_USERNAME"),
    "carsxe": ("SIRAP_CARSXE_API_KEY", "CARSXE_API_KEY"),
}
PROVIDER_NAMES = {"regcheck": "RegCheck", "carsxe": "CarsXE"}
# What the interface shows, in the order it shows it.
FIELDS = ("marca", "modelo", "anio", "version", "vin", "carroceria", "transmision", "combustible", "traccion", "motor", "descripcion")

# fetch(url, params, timeout) -> (HTTP status, body text); raises on a network failure.
Fetcher = Callable[[str, dict, float], tuple]

_LOCK = threading.Lock()
_CACHE: dict[tuple[str, str], tuple[float, dict]] = {}


def credential(provider: str, env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    return next((env[name].strip() for name in CREDENTIALS[provider] if env.get(name, "").strip()), "")


def _section(config: dict) -> dict:
    return (config or {}).get("vehicle_lookup") or {}


def providers_in_order(config: dict) -> list[str]:
    listed = _section(config).get("providers") or []
    return [name for name in (str(item).casefold() for item in listed) if name in CREDENTIALS]


def lookup_switched_on(config: dict) -> bool:
    return bool(_section(config).get("enabled")) and bool(providers_in_order(config))


def usable_providers(config: dict, env: Mapping[str, str] | None = None) -> list[str]:
    """The configured providers that have their credential, in order; empty when the lookup is switched off."""
    if not lookup_switched_on(config):
        return []
    return [name for name in providers_in_order(config) if credential(name, env)]


def _text(value) -> str:
    if isinstance(value, dict):
        value = value.get("CurrentTextValue") or value.get("CurrentValue") or ""
    return " ".join(str(value or "").split())


def _year(value) -> str:
    match = re.search(r"(19|20)\d{2}", _text(value))
    return match.group(0) if match else ""


def _clean(fields: dict) -> dict:
    return {key: fields[key] for key in FIELDS if fields.get(key)}


def parse_regcheck(body: str) -> dict:
    """Fields from a CheckCanada answer (the XML with vehicleJson); empty when it describes no vehicle."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return {}
    raw = next((element.text or "" for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "vehicleJson"), "")
    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    make = _text(data.get("CarMake")) or _text(data.get("MakeDescription"))
    model = _text(data.get("CarModel")) or _text(data.get("ModelDescription"))
    return _clean(dict(
        marca=make, modelo=model, anio=_year(data.get("RegistrationYear")), version=_text(data.get("Trim")),
        vin=_text(data.get("VIN")).upper(), carroceria=_text(data.get("Body") or data.get("BodyStyle")),
        transmision=_text(data.get("Transmission")), combustible=_text(data.get("Fuel") or data.get("FuelType")),
        traccion=_text(data.get("Drive")), motor=_text(data.get("Engine") or data.get("EngineSize")),
        descripcion=_text(data.get("Description")),
    ))


def parse_carsxe(data) -> dict:
    """Fields from a plate decoder answer; empty unless it says success."""
    if not isinstance(data, dict) or data.get("success") is not True:
        return {}
    return _clean(dict(
        marca=_text(data.get("make")), modelo=_text(data.get("model")), anio=_year(data.get("year")),
        version=_text(data.get("trim")), vin=_text(data.get("vin")).upper(),
        carroceria=_text(data.get("body_style") or data.get("style")), transmision=_text(data.get("transmission")),
        combustible=_text(data.get("fuel_type")), traccion=_text(data.get("drive_type")), motor=_text(data.get("engine")),
        descripcion=_text(data.get("description")),
    ))


def _status_from_message(message: str) -> str:
    text = message.casefold()
    if "credit" in text:
        return "no_credit"
    if any(word in text for word in ("username", "api key", "apikey", "unauthori", "not authori", "forbidden", "invalid key")):
        return "access_denied"
    if any(word in text for word in ("not found", "no data", "no vehicle", "no results", "disabled", "invalid registration")):
        return "not_found"
    if "too many" in text or "rate limit" in text:
        return "rate_limited"
    return ""


def _status_from_http(status: int) -> str:
    return {401: "access_denied", 403: "access_denied", 402: "no_credit", 404: "not_found", 429: "rate_limited"}.get(
        status, f"http_{status}")


def default_fetch(url: str, params: dict, timeout: float) -> tuple:
    import requests  # already a dependency of the application

    response = requests.get(url, params=params, timeout=timeout, allow_redirects=False,
                            headers={"Accept": "application/json, text/xml"})
    return response.status_code, response.text


def _ask(provider: str, serial: str, province: str, secret: str, fetch: Fetcher) -> tuple[str, dict]:
    if provider == "regcheck":
        url, params = REGCHECK_URL, {"RegistrationNumber": serial, "state": province, "username": secret}
    else:
        url, params = CARSXE_URL, {"key": secret, "plate": serial, "state": province, "country": "CA"}
    try:
        status, body = fetch(url, params, TIMEOUT_SECONDS)
    except Exception as problem:  # the message could carry the address with the credential: keep only its kind
        logger.warning("%s did not answer (%s)", PROVIDER_NAMES[provider], type(problem).__name__)
        return "no_response", {}
    body = str(body or "")
    if provider == "regcheck":
        if status == 200:
            fields = parse_regcheck(body)
            return ("found", fields) if fields.get("marca") or fields.get("descripcion") else ("not_found", {})
        return _status_from_message(body) or _status_from_http(status), {}
    try:
        data = json.loads(body) if body.strip() else {}
    except json.JSONDecodeError:
        data = {}
    if status == 200:
        fields = parse_carsxe(data)
        if fields.get("marca") or fields.get("descripcion"):
            return "found", fields
    message = data.get("message", "") if isinstance(data, dict) else ""
    return _status_from_message(str(message)) or (_status_from_http(status) if status != 200 else "not_found"), {}


def _record(serial: str, province: str, **values) -> dict:
    return {"serial": serial, "province": province, "lookup_status": values.get("lookup_status", "error"),
            "provider": values.get("provider", ""), "attempts": values.get("attempts", []), "fields": values.get("fields", {})}


def lookup(serial: str, province: str, config: dict, *, env: Mapping[str, str] | None = None,
           fetch: Fetcher | None = None, clock: Callable[[], float] = time.monotonic) -> dict:
    """Look up one Canadian plate. ``lookup_status`` is found, not_found, not_configured, invalid_input,
    access_denied, no_credit, rate_limited, no_response or http_<code>; ``attempts`` says what each provider answered."""
    serial = re.sub(r"[^A-Z0-9]", "", str(serial or "").upper())
    province = re.sub(r"[^A-Z]", "", str(province or "").upper())
    if not serial or province not in CANADA_JURISDICTIONS:
        return _record(serial, province, lookup_status="invalid_input")
    providers = usable_providers(config, env)
    if not providers:
        return _record(serial, province, lookup_status="not_configured")
    key = (province, serial)
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and cached[0] > clock():
            return json.loads(json.dumps(cached[1]))
    attempts, last = [], "not_found"
    for provider in providers:
        status, fields = _ask(provider, serial, province, credential(provider, env), fetch or default_fetch)
        attempts.append({"provider": provider, "status": status})
        logger.info("%s lookup %s:%s -> %s", PROVIDER_NAMES[provider], province, serial, status)
        if status == "found":
            record = _record(serial, province, lookup_status="found", provider=provider, attempts=attempts, fields=fields)
            break
        last = status
    else:
        # The most telling failure: a refusal or no credit says more than "not found" from the other provider.
        order = ("access_denied", "no_credit", "rate_limited", "no_response")
        last = next((status for status in order if any(a["status"] == status for a in attempts)), last)
        record = _record(serial, province, lookup_status=last, attempts=attempts)
    with _LOCK:
        if len(_CACHE) >= CACHE_MAX_ENTRIES:
            _CACHE.pop(min(_CACHE, key=lambda item: _CACHE[item][0]))
        seconds = CACHE_SECONDS_FOUND if record["lookup_status"] == "found" else CACHE_SECONDS_OTHER
        _CACHE[key] = (clock() + seconds, json.loads(json.dumps(record)))
    return record


def vehicle_fields(record: dict) -> dict:
    """The values the interface shows; empty unless a provider found the plate."""
    return dict(record.get("fields") or {}) if record.get("lookup_status") == "found" else {}


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()
