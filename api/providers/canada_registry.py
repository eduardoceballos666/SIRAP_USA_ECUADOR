"""Canadian vehicle details come from the local country-scoped registry."""
from src.plate_identity import public_plate_record


def lookup(identity, store):
    vehicle = store.get_vehicle(identity.key)
    return {"estado": "completado", "placa": identity.serial, **identity.as_dict(),
            "vehiculo": public_plate_record(vehicle) if vehicle else {},
            "fuentes": {"local": "encontrado" if vehicle else "sin_registro"}}
