"""Identity correlation is evidence-based and never dispatches layout commands."""

import asyncio

import pytest

from pytrain_mcp.identity import bluetooth_fields, normalize_bt_id, resolve_identity


@pytest.mark.parametrize(
    "value,expected",
    [
        (0x1234, "1234"),
        ("abcd", "ABCD"),
        ("0001", "0001"),
        ("FFFE", "FFFE"),
        (0, None),
        (65535, None),
        ("0000", None),
        ("ffff", None),
        (None, None),
        (True, None),
        (-1, None),
        (65536, None),
        ("00:12:34:56:78:90", None),
        ("unknown", None),
        ("12345", None),
        (1.0, None),
    ],
)
def test_bluetooth_identifier_format_and_sentinels(value, expected):
    assert normalize_bt_id(value) == expected


def test_bluetooth_unknown_states_are_distinguishable():
    assert bluetooth_fields()["bt_id_status"] == "missing"
    assert bluetooth_fields(bt_int=None)["bt_id_status"] == "null"
    assert bluetooth_fields(bt_int=0)["bt_id_status"] == "sentinel"
    assert bluetooth_fields(bt_int=65535, bt_id=None)["bt_id_status"] == "sentinel"
    assert bluetooth_fields(bt_id="garbage")["bt_id_status"] == "invalid"
    assert bluetooth_fields(bt_int=123, known=False)["bt_id_status"] == "unknown"
    assert bluetooth_fields(bt_int=0xABCD) == {"bt_id": "ABCD", "bt_id_status": "known"}


def row(address, bt=None, name="Amtrak SW1", number="0737", scope="engine"):
    return {
        "scope": scope,
        "tmcc_id": address,
        "bt_id": bt,
        "road_name": name,
        "road_number": number,
    }


def test_exact_id_wins_over_four_digit_preference_and_query():
    roster = [row(37, "1234"), row(737, "1234")]
    result = resolve_identity(roster, query="other", tmcc_id=37)
    assert result["status"] == "explicit"
    assert result["selected"]["tmcc_id"] == 37
    assert resolve_identity(roster, tmcc_id=1234)["status"] == "missing"  # BT is not TMCC
    assert resolve_identity(roster, tmcc_id=True)["status"] == "missing"


def test_verified_bluetooth_group_prefers_one_four_digit_address():
    roster = [row(37, "abcd"), row(737, "ABCD", number="737")]
    result = resolve_identity(roster, query="Amtrak")
    assert result["status"] == "correlated"
    assert result["selected"]["tmcc_id"] == 737
    assert result["identity_groups"][0]["bt_id"] == "ABCD"
    assert resolve_identity(roster + [row(1737, "ABCD")], query="Amtrak")["status"] == "ambiguous"


@pytest.mark.parametrize(
    "identifiers", [(None, None), ("0000", "0000"), ("FFFF", "FFFF"), ("1234", "5678")]
)
def test_names_and_numbers_do_not_merge_unverified_records(identifiers):
    roster = [row(37, identifiers[0]), row(737, identifiers[1])]
    assert resolve_identity(roster, query="Amtrak")["status"] == "ambiguous"


def test_conflicting_metadata_keeps_bluetooth_collision_ambiguous():
    for name, number in (("Other SW1", "0737"), ("Amtrak SW1", "0738")):
        result = resolve_identity([row(37, "1234"), row(737, "1234", name, number)], query="0737")
        assert result["status"] == "ambiguous"
        assert result["selected"] is None
        assert result["identity_groups"][0]["metadata_conflict"] is True


def test_engine_and_train_namespaces_are_separate():
    roster = [row(37, "1234"), row(737, "1234", scope="train")]
    assert resolve_identity(roster, query="Amtrak")["selected"]["tmcc_id"] == 37
    assert resolve_identity(roster, query="Amtrak", scope="train")["selected"]["tmcc_id"] == 737
    assert resolve_identity(roster, query="missing")["status"] == "missing"


def test_native_snapshot_copies_only_normalized_bluetooth_metadata():
    from test_native import SCOPES, Runtime, State

    from pytrain_mcp.native import NativeBackend

    async def run():
        state = State("ENGINE", 37, raw={"control": "legacy"})
        state.bt_int = 0xABCD
        state.bt_id = "abcd"
        runtime = Runtime(states=[state])
        backend = NativeBackend(
            server="localhost", runtime_factory=lambda *a, **k: runtime, scope_map=SCOPES
        )
        await backend.start()
        try:
            snapshot = await backend.get_component("engine", 37)
            assert snapshot["bt_id"] == "ABCD"
            assert snapshot["bt_id_status"] == "known"
            state.bt_int = 65535
            state.bt_id = None
            assert (await backend.get_component("engine", 37))["bt_id_status"] == "sentinel"
        finally:
            await backend.aclose()

    asyncio.run(run())


@pytest.mark.parametrize("engine_type", ["Diesel switcher", "diesel_switcher", "DIESEL SWITCHER"])
def test_descriptive_query_combines_name_and_reported_type(engine_type):
    switcher = dict(row(737, "ABCD"), engine_type=engine_type)
    diesel = dict(row(41, "2222", name="Amtrak E8", number="0410"), engine_type="Diesel")
    result = resolve_identity([switcher, diesel], query="Amtrak switcher")
    assert result["selected"] == switcher
    assert result["status"] == "unique"


def test_descriptive_query_preserves_bluetooth_correlation_and_exact_id():
    roster = [
        dict(row(37, "ABCD"), engine_type="Diesel switcher"),
        dict(row(737, "ABCD"), engine_type="Diesel switcher"),
    ]
    assert resolve_identity(roster, query="Amtrak switcher")["selected"]["tmcc_id"] == 737
    assert (
        resolve_identity(roster, query="Amtrak switcher", tmcc_id=37)["selected"]["tmcc_id"] == 37
    )
    unverified = [dict(item, bt_id=None) for item in roster]
    assert resolve_identity(unverified, query="Amtrak switcher")["selected"] is None


def test_descriptive_query_keeps_multiple_distinct_switchers_ambiguous():
    roster = [
        dict(row(37, "1111"), engine_type="Diesel switcher"),
        dict(row(38, "2222", name="Amtrak SW8", number="0038"), engine_type="Diesel switcher"),
    ]
    result = resolve_identity(roster, query="Amtrak switcher")
    assert result["status"] == "ambiguous" and result["selected"] is None
    assert len(result["candidates"]) == 2


@pytest.mark.parametrize(
    "query", ["Amtrak switcher", "Amtrak swticher", "Amtrak steam switcher", "Amtrak 1234 switcher"]
)
def test_descriptive_query_never_guesses_missing_terms_or_type(query):
    roster = [row(37, "1234")]
    assert resolve_identity(roster, query=query)["status"] == "missing"
    roster[0]["engine_type"] = "Diesel switcher"
    if query != "Amtrak switcher":
        assert resolve_identity(roster, query=query)["status"] == "missing"
