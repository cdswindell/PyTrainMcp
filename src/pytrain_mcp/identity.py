"""Conservative roster identity correlation using PyTrain's 16-bit Bluetooth ID.

This is a Lionel identifier, not a Bluetooth MAC or a TMCC control address.
Correlation is evidence, not a guarantee that identifiers are globally unique.
"""

import re
from typing import Any

from .model_names import canonical_model_names

_MISSING = object()


def normalize_bt_id(value: Any) -> str | None:
    if type(value) is int:
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9A-Fa-f]{1,4}", value.strip()):
        number = int(value.strip(), 16)
    else:
        return None
    return f"{number:04X}" if 0 < number < 65535 else None


def bluetooth_fields(
    *, bt_int: Any = _MISSING, bt_id: Any = _MISSING, known: bool | None = True
) -> dict[str, Any]:
    if known is not True:
        return {"bt_id": None, "bt_id_status": "unknown"}
    value = bt_int if bt_int is not _MISSING and bt_int is not None else bt_id
    if value is _MISSING:
        status = "null" if bt_int is None else "missing"
    elif value is None:
        status = "null"
    elif normalize_bt_id(value):
        status = "known"
    elif (type(value) is int and value in (0, 65535)) or (
        isinstance(value, str) and value.strip().upper() in ("0", "0000", "FFFF")
    ):
        status = "sentinel"
    else:
        status = "invalid"
    return {"bt_id": normalize_bt_id(value), "bt_id_status": status}


def _text(value: Any, *, number: bool = False) -> str:
    if not isinstance(value, str):
        return ""
    normalized = " ".join(value.casefold().split())
    return str(int(normalized)) if number and normalized.isdecimal() else normalized


def _matches_query(row: dict[str, Any], term: str) -> bool:
    road_number = _text(row.get("road_number"))
    if term in road_number:
        return True
    term = canonical_model_names(term)
    road_name = canonical_model_names(_text(row.get("road_name")))
    models = set(re.findall(r"\bgp[0-9]+\b", term))
    if models and not models <= set(re.findall(r"\bgp[0-9]+\b", road_name)):
        return False
    identity = [road_name, road_number]
    if any(term in value for value in identity):
        return True
    # Combine exact words from a name/number and reported equipment metadata.
    # No model-name lookup, fuzzy spelling, ID inference, or assumed type.
    tokens = set(re.findall(r"[^\W_]+", term))
    name_tokens = set(re.findall(r"[^\W_]+", " ".join(identity)))
    description = " ".join(_text(row.get(field)) for field in ("engine_type", "engine_class"))
    type_tokens = set(re.findall(r"[^\W_]+", description))
    return (
        len(tokens) >= 2
        and bool(tokens & name_tokens)
        and bool(tokens & type_tokens)
        and tokens <= name_tokens | type_tokens
    )


def _compound_name_match(row: dict[str, Any], query: str) -> str | None:
    """Match whole alphabetic name spans with equivalent spaces/hyphens, never digits."""
    words = re.findall(r"[^\W_]+", query)
    if not words or not all(word.isalpha() for word in words):
        return None
    if re.sub(r"[^\W_]+|[\s-]+", "", query):
        return None
    target = "".join(words).casefold()
    name = row.get("road_name")
    if not isinstance(name, str):
        return None
    pieces = list(re.finditer(r"[^\W_]+", name))
    for start in range(len(pieces)):
        joined = ""
        for end in range(start, len(pieces)):
            piece = pieces[end]
            if not piece.group().isalpha():
                break
            if (
                end > start
                and re.fullmatch(r"[\s-]+", name[pieces[end - 1].end() : piece.start()]) is None
            ):
                break
            joined += piece.group().casefold()
            if not target.startswith(joined):
                break
            if joined == target:
                return name[pieces[start].start() : piece.end()]
    return None


def _conflicts(rows: list[dict[str, Any]]) -> bool:
    return any(
        len({normalized for row in rows if (normalized := _text(row.get(field), number=number))})
        > 1
        for field, number in (("road_name", False), ("road_number", True))
    )


def resolve_identity(
    rows: list[dict[str, Any]],
    *,
    query: str | None = None,
    tmcc_id: int | None = None,
    scope: str = "engine",
) -> dict[str, Any]:
    """Resolve snapshots without sending a command or guessing missing identities.

    Explicit TMCC IDs win. Descriptions combine name/number words with reported
    engine type/class words only. A match may expand to records sharing a known
    Bluetooth ID; conflicting metadata or multiple distinct identities require
    caller clarification. Prefer a sole four-digit address only within a
    consistent Bluetooth-correlated group. Missing IDs never correlate records.
    """
    scoped = [
        row
        for row in rows
        if row.get("scope") == scope
        and type(row.get("tmcc_id")) is int
        and 1 <= row["tmcc_id"] <= 9999
    ]
    if tmcc_id is not None:
        matches = [row for row in scoped if type(tmcc_id) is int and row["tmcc_id"] == tmcc_id]
        status = "explicit" if len(matches) == 1 else "ambiguous" if matches else "missing"
        return {
            "status": status,
            "selected": matches[0] if len(matches) == 1 else None,
            "candidates": matches,
            "identity_groups": [],
        }
    term = _text(query)
    matches = [row for row in scoped if term and _matches_query(row, term)]
    matched_query = None
    if not matches and term:
        spaced = [(row, _compound_name_match(row, term)) for row in scoped]
        matches = [row for row, match in spaced if match is not None]
        matched_query = next((match for _, match in spaced if match is not None), None)
    if (
        not matches
        and len(term) > 3
        and term.endswith("s")
        and not term.endswith(("ss", "'s", "’s"))
    ):
        singular = term[:-1]
        alternatives = [row for row in scoped if _matches_query(row, singular)]
        singular_query = " ".join(query.split())[:-1]
        if not alternatives:
            spaced = [(row, _compound_name_match(row, singular)) for row in scoped]
            alternatives = [row for row, match in spaced if match is not None]
            singular_query = next(
                (match for _, match in spaced if match is not None), singular_query
            )
        if alternatives:
            # The original plural did not resolve. Offer a roster search only,
            # never auto-select or promote a remembered startup from this fallback.
            return {
                "status": "missing",
                "selected": None,
                "candidates": alternatives,
                "identity_groups": [],
                "matched_query": singular_query,
                "match_mode": "plural_roster_search",
            }
    bt_ids = {bt for row in matches if (bt := normalize_bt_id(row.get("bt_id")))}
    candidates = [
        row for row in scoped if row in matches or (normalize_bt_id(row.get("bt_id")) in bt_ids)
    ]
    groups: dict[str, list[dict[str, Any]]] = {}
    for index, row in enumerate(candidates):
        bt = normalize_bt_id(row.get("bt_id"))
        # Missing IDs receive separate group keys, never a common null identity.
        groups.setdefault("bt:" + bt if bt else f"unverified:{index}", []).append(row)
    evidence = [
        {
            "bt_id": key[3:] if key.startswith("bt:") else None,
            "tmcc_ids": [row["tmcc_id"] for row in members],
            "metadata_conflict": _conflicts(members),
        }
        for key, members in groups.items()
    ]
    selected = None
    status = "missing" if not candidates else "ambiguous"
    if len(groups) == 1:
        members = next(iter(groups.values()))
        if len(members) == 1:
            selected, status = members[0], "unique"
        elif not _conflicts(members):
            d4 = [row for row in members if row["tmcc_id"] > 99]
            if len(d4) == 1:
                selected, status = d4[0], "correlated"
    result = {
        "status": status,
        "selected": selected,
        "candidates": candidates,
        "identity_groups": evidence,
    }
    if matched_query is not None:
        result.update(matched_query=matched_query, match_mode="compound_spacing")
    return result
