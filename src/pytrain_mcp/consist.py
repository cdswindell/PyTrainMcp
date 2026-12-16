"""Read-only consist descriptions; no native imports, writes, or state creation."""

from typing import Any


def _integer(value):
    return value if type(value) is int and value >= 0 else None


def _boolean(value):
    return value if type(value) is bool else None


def describe_members(state: Any, known: bool | None) -> dict[str, Any]:
    if known is not True:
        components = None
    else:
        components = getattr(state, "consist_components", None)
    members = None
    if isinstance(components, (list, tuple)):
        members = []
        for index, component in enumerate(components):
            address = _integer(getattr(component, "tmcc_id", None))
            address = address if address is not None and 1 <= address <= 9999 else None
            record = _integer(getattr(component, "rec_no", None))
            record = record if record is not None and record < 65535 else None
            position = getattr(component, "position", None)
            orientation = getattr(component, "direction", None)
            members.append(
                {
                    "index": index,
                    "tmcc_id": address,
                    "record_no": record,
                    "position": position if isinstance(position, str) else None,
                    "orientation": orientation if isinstance(orientation, str) else None,
                    "flags": _integer(getattr(component, "flags", None)),
                    "is_head": _boolean(getattr(component, "is_head", None)),
                    "is_train_link": _boolean(getattr(component, "is_train_link", None)),
                    "is_accessory": _boolean(getattr(component, "is_accessory", None)),
                    "horn_masked": _boolean(getattr(component, "is_horn_masked", None)),
                    "dialogue_masked": _boolean(getattr(component, "is_dialog_masked", None)),
                    "legacy_flag": _boolean(getattr(component, "is_tmcc2", None)),
                    "d4_record": record is not None,
                    "resolution": "unresolved",
                    "identity": None,
                }
            )
    head = _integer(getattr(state, "head_tmcc_id", None)) if known is True else None
    head = head if head is not None and 1 <= head <= 9999 else None
    return {
        "head_tmcc_id": head,
        "consist_members": members,
        "consist_status": "unknown" if members is None else "reported",
        "consist_note": "Ordered membership reported by PyTrain; unresolved members are retained. "
        "Upstream D4 decoding may omit unavailable record references; "
        "this snapshot does not reconstruct unreported records.",
    }
