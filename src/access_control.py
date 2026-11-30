"""Regla de decisión de acceso y controlador de barrera de SIRAP.

Regla (en este orden):

1. Sin placa válida, confianza del detector menor que su umbral de decisión calibrado en *val*
   (umbral provisional RT-DETRv2, calibrado por perfil) o confianza OCR menor que el umbral → **VERIFICACION_MANUAL**.
2. Placa en la lista **RESTRINGIDA** vigente → **DENEGADO**.
3. Placa en la lista **BLANCA** vigente → **AUTORIZADO**.
4. Placa no registrada pero a distancia ≤ 1 de una registrada (posible error del OCR)
   → **VERIFICACION_MANUAL**, sugiriendo la placa parecida.
5. Placa registrada sin autorización vigente, o no registrada → **NO_REGISTRADO**.

La decisión **nunca** abre la barrera por sí sola: la interfaz pide la acción del operador
(«Registrar y Abrir Barrera») y solo la habilita cuando el resultado es AUTORIZADO. La apertura
manual de contingencia exige un motivo y queda registrada en el historial.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from src.data_processing import closest_plate, is_valid_plate
from src.utils import get_logger, get_secret

logger = get_logger("sirap.access")


@dataclass
class AccessDecision:
    """Resultado de evaluar una placa contra las listas."""

    resultado: str                       # AUTORIZADO | DENEGADO | NO_REGISTRADO | VERIFICACION_MANUAL
    titulo: str                          # texto grande de la tarjeta de resultado
    detalle: str                         # subtítulo (lista o motivo)
    lista: str | None = None             # BLANCA | RESTRINGIDA | None
    vehiculo: dict[str, Any] | None = None
    sugerencia: str | None = None        # placa registrada parecida (posible error de OCR)
    motivos: list[str] = field(default_factory=list)

    @property
    def permite_apertura(self) -> bool:
        """Solo un AUTORIZADO habilita la apertura normal de la barrera."""
        return self.resultado == "AUTORIZADO"


def decide_access(plate: str | None, ocr_confidence: float, store: Any,
                  confidence_threshold: float = 0.94, max_similar_distance: int = 1,
                  det_confidence: float | None = None, det_threshold: float = 0.0) -> AccessDecision:
    """Aplica la regla de decisión de SIRAP.

    Args:
        plate: placa normalizada ``XXX-0000`` (o ``None`` si no se pudo leer).
        ocr_confidence: confianza del OCR (0–1). Use 1.0 cuando el operador escribe la placa.
        store: almacén con ``get_vehicle(placa)`` y ``registered_plates()`` (``src.storage.CsvStore``).
        confidence_threshold: umbral bajo el cual se pide verificación manual.
        max_similar_distance: distancia de Levenshtein para sugerir una placa registrada parecida.
        det_confidence: confianza del detector RT-DETRv2 (``None`` si la placa se escribió a mano).
        det_threshold: umbral de decisión del detector (``conf_decision`` calibrado en *val*).

    Returns:
        La ``AccessDecision`` correspondiente.
    """
    if not plate or not is_valid_plate(plate):
        return AccessDecision("VERIFICACION_MANUAL", "VERIFICACIÓN MANUAL", "PLACA NO LEGIBLE",
                              motivos=["No se obtuvo una placa con formato válido (XXX-0000)."])

    vehicle = store.get_vehicle(plate)
    if det_confidence is not None and det_confidence < det_threshold:
        return AccessDecision("VERIFICACION_MANUAL", "VERIFICACIÓN MANUAL", "DETECCIÓN DUDOSA", vehiculo=vehicle,
                              motivos=[f"Confianza del detector {det_confidence:.0%} < umbral {det_threshold:.0%}."])
    low_confidence = ocr_confidence < confidence_threshold
    if low_confidence:
        decision = AccessDecision("VERIFICACION_MANUAL", "VERIFICACIÓN MANUAL", "CONFIANZA OCR BAJA",
                                  vehiculo=vehicle,
                                  motivos=[f"Confianza OCR {ocr_confidence:.0%} < umbral {confidence_threshold:.0%}."])
        if vehicle is None:
            decision.sugerencia = _suggest(plate, store, max_similar_distance)
        return decision

    if vehicle is not None:
        auth = vehicle.get("autorizacion")
        if auth and auth.get("lista") == "RESTRINGIDA":
            return AccessDecision("DENEGADO", "ACCESO DENEGADO", "LISTA RESTRINGIDA", "RESTRINGIDA", vehicle,
                                  motivos=[auth.get("motivo") or "Placa en lista restringida."])
        if auth and auth.get("lista") == "BLANCA":
            return AccessDecision("AUTORIZADO", "ACCESO AUTORIZADO", "LISTA BLANCA", "BLANCA", vehicle,
                                  motivos=[auth.get("motivo") or "Placa en lista blanca vigente."])
        return AccessDecision("NO_REGISTRADO", "SIN AUTORIZACIÓN", "REGISTRADO SIN PERMISO VIGENTE", None, vehicle,
                              motivos=["El vehículo existe pero no tiene una autorización vigente."])

    suggestion = _suggest(plate, store, max_similar_distance)
    if suggestion:
        return AccessDecision("VERIFICACION_MANUAL", "VERIFICACIÓN MANUAL", f"¿QUISO DECIR {suggestion}?",
                              sugerencia=suggestion,
                              motivos=[f"La lectura difiere en un carácter de la placa registrada {suggestion}."])
    return AccessDecision("NO_REGISTRADO", "ACCESO NO REGISTRADO", "PLACA NO REGISTRADA",
                          motivos=["La placa no está en el registro CSV de vehículos."])


def _suggest(plate: str, store: Any, max_distance: int) -> str | None:
    candidate, distance = closest_plate(plate, store.registered_plates())
    return candidate if candidate and 0 < distance <= max_distance else None


def decide_usa_access(plate, jurisdiction, ocr_confidence, store, *, det_confidence=None,
                      temporal_confirmed=False, automatic_enabled=True):
    return decide_regional_access(plate, jurisdiction, ocr_confidence, store, country="usa",
                                  det_confidence=det_confidence, temporal_confirmed=temporal_confirmed,
                                  automatic_enabled=automatic_enabled)


def decide_regional_access(plate, jurisdiction, ocr_confidence, store, *, country, det_confidence=None,
                           temporal_confirmed=False, automatic_enabled):
    """Use the exact issuing jurisdiction and serial within the selected country."""
    import math
    from src.plate_identity import normalize_identity, public_plate_record
    try:
        identity=normalize_identity(plate,country,jurisdiction)
    except ValueError:
        if country == 'canada':
            return AccessDecision('VERIFICACION_MANUAL', 'VERIFICACIÓN MANUAL', 'JURISDICCIÓN O MATRÍCULA SIN CONFIRMAR',
                                  motivos=['Confirme la provincia o el territorio y la matrícula.'])
        return AccessDecision('VERIFICACION_MANUAL','VERIFICACIÓN MANUAL','ESTADO O MATRÍCULA SIN CONFIRMAR',
                              motivos=['Confirme la matrícula y su estado emisor; no se deduce el estado por ubicación.'])
    raw_vehicle=store.get_vehicle(identity.key)
    vehicle=public_plate_record(raw_vehicle) if raw_vehicle else None
    if not math.isfinite(ocr_confidence) or ocr_confidence<.94:
        return AccessDecision('VERIFICACION_MANUAL','VERIFICACIÓN MANUAL','CONFIANZA OCR BAJA',vehiculo=vehicle,
                              motivos=['La mínima probabilidad por carácter debe ser al menos 0,94.'])
    if det_confidence is not None and (not math.isfinite(det_confidence) or det_confidence<.70):
        return AccessDecision('VERIFICACION_MANUAL','VERIFICACIÓN MANUAL','DETECCIÓN DUDOSA',vehiculo=vehicle,
                              motivos=['La confianza del detector debe ser al menos 0,70.'])
    authorization=(vehicle or {}).get('autorizacion') or {}
    if authorization.get('lista')=='RESTRINGIDA':
        return AccessDecision('DENEGADO','ACCESO DENEGADO','LISTA RESTRINGIDA','RESTRINGIDA',vehicle,
                              motivos=[authorization.get('motivo') or 'Placa en lista restringida vigente.'])
    if authorization.get('lista')=='BLANCA':
        if automatic_enabled and temporal_confirmed and det_confidence is not None:
            return AccessDecision('AUTORIZADO','ACCESO AUTORIZADO','LISTA BLANCA','BLANCA',vehicle,
                                  motivos=['Estado y matrícula confirmados en dos cuadros distintos en el servidor.'])
        detail='CONFIRMACIÓN TEMPORAL PENDIENTE' if automatic_enabled else 'APERTURA AUTOMÁTICA DESACTIVADA'
        return AccessDecision('VERIFICACION_MANUAL','VERIFICACIÓN MANUAL',detail,'BLANCA',vehicle,
                              motivos=['Apertura automática desactivada para este perfil.'] if not automatic_enabled else
                                     ['La lista blanca está vigente; faltan dos cuadros distintos confirmados por el servidor.'])
    return AccessDecision('NO_REGISTRADO','SIN AUTORIZACIÓN',
                          'REGISTRADO SIN PERMISO VIGENTE' if vehicle else 'PLACA NO REGISTRADA',vehiculo=vehicle,
                          motivos=['Consulte o registre la combinación exacta de jurisdicción y matrícula.'])


# --------------------------------------------------------------------------------------------
# Barrera
# --------------------------------------------------------------------------------------------

class BarrierController(Protocol):
    """Interfaz de un controlador de barrera."""

    def open(self, garita: str, motivo: str) -> bool:  # pragma: no cover - protocolo
        """Envía la orden de apertura; devuelve ``True`` si el dispositivo la confirmó."""


class SimulatedBarrier:
    """Barrera simulada: registra la orden en el log pero no mueve ningún dispositivo."""

    simulated = True

    def open(self, garita: str, motivo: str) -> bool:
        logger.info("[SIMULADA] Apertura de barrera en %s (%s)", garita, motivo)
        return True


class HttpBarrier:
    """Envía la orden a un controlador HTTP (relé/PLC) protegido con un token.

    Variables: ``BARRERA_URL`` (p. ej. ``https://garita3.local/abrir``) y ``BARRERA_TOKEN``.
    """

    simulated = False

    def __init__(self, url: str, token: str, timeout_s: float = 3.0):
        if not url.startswith("https://"):
            raise ValueError("BARRERA_URL debe usar HTTPS.")
        self.url, self.token, self.timeout_s = url, token, timeout_s

    def open(self, garita: str, motivo: str) -> bool:
        return self._open(garita, motivo)

    def open_operation(self, operation_id: str, garita: str, motivo: str) -> bool:
        """One request; pass the durable ID to controllers that support deduplication."""
        return self._open(garita, motivo, operation_id)

    def _open(self, garita: str, motivo: str, operation_id: str | None = None) -> bool:
        import json
        import urllib.request

        payload = {"garita": garita, "motivo": motivo}
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        if operation_id:
            payload["operacion_id"] = operation_id
            headers["Idempotency-Key"] = operation_id
        request = urllib.request.Request(
            self.url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        opener=urllib.request.build_opener(NoRedirect())
        try:
            with opener.open(request, timeout=self.timeout_s) as response:  # noqa: S310
                return 200 <= response.status < 300
        except OSError as exc:
            logger.error("La barrera de %s no respondió: %s", garita, exc)
            return False


def barrier_from_config(config: dict[str, Any]) -> BarrierController:
    """Crea la barrera según ``config['barrera']['modo']`` (``simulada`` por defecto)."""
    cfg = config.get("barrera", {})
    if cfg.get("modo") == "http":
        url, token = get_secret("BARRERA_URL"), get_secret("BARRERA_TOKEN")
        if url and token:
            return HttpBarrier(url, token, cfg.get("timeout_s", 3))
        logger.warning("Modo de barrera http sin BARRERA_URL/BARRERA_TOKEN: se usa la barrera simulada.")
    return SimulatedBarrier()

