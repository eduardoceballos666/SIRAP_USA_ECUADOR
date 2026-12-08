"""Run SIRAP for the manual's screenshots: the real API and interface, a scratch registry, a simulated reading.

    python docs/manual/screenshot_server.py [port]        # default 8790; Ctrl+C stops it

Only two answers are simulated, because the private detector and the paid lookups are not part of the repository:

* ``/api/recognize`` reads the drawn demo plate of the scene (``DEMO123`` from Ontario for Canada, ``KDM4827`` from
  Texas for the United States of America, ``GSA-1234`` for Ecuador) wherever the plate box of the demo scenes is;
* the Canadian vehicle lookup answers as CarsXE would, with a fictitious vehicle (no request leaves the computer).

Everything else (sign-in, the two-frame confirmation, the access rules, the registry, History and Dashboard) is the
application's own code running against a temporary data folder seeded with fictitious vehicles and DEMO operations.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(tempfile.mkdtemp(prefix="sirap_manual_"))
os.environ.update(
    SIRAP_DATA_DIR=str(DATA), SIRAP_GITHUB_REQUIRED="0", SIRAP_DATA_GITHUB_TOKEN="",
    SIRAP_JWT_SECRET="manual-screenshots-only", FASTAPI_OTEL_AUTO_CONFIGURE="false",
    SIRAP_CARSXE_API_KEY="simulated-for-the-manual", SIRAP_FRONTEND_DIST=str(ROOT / "frontend" / "dist"),
)
for name in ("SIRAP_REGCHECK_USERNAME", "REGCHECK_USERNAME"):
    os.environ.pop(name, None)
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from src.model import Recognition  # noqa: E402

PLATE_BOX = (314.0, 229.0, 414.0, 279.0)  # where take_screenshots.py draws the demo plate on data/samples/garita1
READINGS = {
    "canada": dict(plate="DEMO123", jurisdiction="ON", jurisdiction_name="Ontario", jurisdiction_status="name_read",
                   identity_key="CA:ON:DEMO123", lookup_key="CA:ON:DEMO123"),
    "usa": dict(plate="KDM4827", jurisdiction="TX", jurisdiction_name="Texas", jurisdiction_status="name_read",
                identity_key="US:TX:KDM4827", lookup_key="US:TX:KDM4827"),
    "ecuador": dict(plate="GSA-1234", identity_key="GSA-1234", lookup_key="GSA-1234"),
}
DEMO_VEHICLE = dict(marca="Toyota", modelo="Camry", anio="2021", color="", vin="DEMOVIN0000000123",
                    carroceria="Sedan", transmision="Automatic", combustible="Gasoline", traccion="FWD",
                    motor="2.5L 4-cylinder", descripcion="2021 Toyota Camry")


class DemoPipeline:
    """Same interface as the application's pipeline; it 'reads' the drawn demo plate."""

    def __init__(self, country: str):
        self.country = country
        self.detector = SimpleNamespace(is_model=True, name="OpenVINO detector",
                                        model_path=str(ROOT / "models/shared/detector/rtdetrv2_s/seed_2/openvino/openvino_model.xml"))

    def _reading(self, image):
        x1, y1, x2, y2 = (int(v) for v in PLATE_BOX)
        crop = image[y1:y2, x1:x2] if image.shape[0] >= y2 and image.shape[1] >= x2 else image
        return Recognition(timings_ms={"detector": 74.0, "total": 118.0}, ocr_confidence=0.992, ocr_mean_confidence=0.995, det_confidence=0.93, box=PLATE_BOX, crop=crop,
                           detector=self.detector.name, candidates=1, country=self.country, plate_raw=READINGS[self.country]["plate"],
                           **READINGS[self.country])

    def recognize_many(self, image):
        return [self._reading(image)]

    def recognize(self, image):
        return self._reading(image)


def canada_demo_history(store, n: int = 90, days: int = 7) -> None:
    """DEMO operations as the Canadian profile records them: automatic opening is off there."""
    import random
    from datetime import datetime, timedelta
    rng = random.Random(7)
    outcomes = [("VERIFICACION_MANUAL", "SOLO_REGISTRO", "CA:ON:DEMO123"), ("VERIFICACION_MANUAL", "APERTURA_MANUAL", "CA:ON:DEMO123"),
                ("DENEGADO", "RECHAZO", "CA:QC:DEMO456"), ("NO_REGISTRADO", "RECHAZO", "CA:AB:DEMO321"),
                ("VERIFICACION_MANUAL", "SOLO_REGISTRO", "CA:BC:DEMO789")]
    from src.utils import now_local
    now = now_local()
    for _ in range(n):
        result, action, key = rng.choice(outcomes)
        jurisdiction, serial = key.split(":")[1:]
        when = now - timedelta(minutes=rng.randint(5, days * 24 * 60))
        store.log_operation(garita=rng.choice(["Garita 1", "Garita 2", "Garita 3"]), operador="Operador de garita",
                            tipo_movimiento=rng.choice(["ENTRADA", "SALIDA"]), resultado=result, accion=action,
                            placa_leida=serial, placa_final=serial, confianza_ocr=round(rng.uniform(.95, .999), 3), origen="DEMO",
                            fecha_hora=when, country="canada", jurisdiction=jurisdiction, identity_key=key,
                            motivo="Verified by the operator (demo)" if action == "APERTURA_MANUAL" else None)


def main() -> None:
    import uvicorn
    from api import deps, main as api_main
    from api.routers import recognition

    pipelines = {country: DemoPipeline(country) for country in READINGS}
    for module in (deps, api_main, recognition):
        module.get_pipeline = lambda country="ecuador": pipelines[country]

    def simulated_carsxe(serial, province, config, **_kwargs):
        found = (serial, province) == ("DEMO123", "ON")
        return {"serial": serial, "province": province, "lookup_status": "found" if found else "not_found",
                "provider": "carsxe" if found else "", "attempts": [{"provider": "carsxe", "status": "found" if found else "not_found"}],
                "fields": dict(DEMO_VEHICLE) if found else {}}
    recognition.canada_vehicle_api.lookup = simulated_carsxe
    recognition._query_sri = lambda *args, **kwargs: {}

    store = deps.get_store()
    for usuario, nombre, rol in (("operador", "Operador de garita", "OPERADOR"), ("supervisor", "Supervisor", "SUPERVISOR"),
                                 ("admin", "Administrador", "ADMINISTRADOR")):
        store.add_user(usuario, nombre, rol)
    from api.security import ensure_credentials_table
    ensure_credentials_table(store)  # demo password: SIRAP_DEMO_PASSWORD, never printed
    for gate in ("Garita 1", "Garita 2", "Garita 3"):
        store.add_garita(gate, "Demo site")
    for key, marca, modelo, color, tipo in (("CA:ON:DEMO123", "Toyota", "Camry", "Grey", "LIVIANO"),
                                            ("CA:QC:DEMO456", "Ford", "F-150", "Blue", "LIVIANO"),
                                            ("CA:BC:DEMO789", "Kenworth", "T680", "White", "CAMION")):
        store.upsert_vehicle(key, marca, modelo, color, tipo, "Demo owner", "Demo carrier")
    store.set_authorization("CA:ON:DEMO123", "BLANCA", "Fictitious vehicle for the manual")
    store.set_authorization("CA:QC:DEMO456", "RESTRINGIDA", "Fictitious vehicle for the manual")
    store.load_demo_history(120, country="usa")
    canada_demo_history(store)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8790
    print(f"SIRAP for the manual on http://127.0.0.1:{port} (data in {DATA})", flush=True)
    uvicorn.run(api_main.app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
