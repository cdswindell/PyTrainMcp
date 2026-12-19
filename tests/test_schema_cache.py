"""Schema caching never caches argument approval or aliases mutable tool metadata."""

import asyncio
from copy import deepcopy
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator, SchemaError

from pytrain_mcp.ai.interpreter import (
    CommandInterpreter,
    _check_schema_json,
    _check_tool_schema,
)
from pytrain_mcp.ai.models import ToolCall
from pytrain_mcp.interfaces import ToolDefinition, ToolPage


@pytest.fixture(autouse=True)
def clear_schema_cache():
    _check_schema_json.cache_clear()
    yield
    _check_schema_json.cache_clear()


def schema(maximum=10):
    return {
        "type": "object",
        "properties": {"count": {"type": "integer", "maximum": maximum}},
        "required": ["count"],
    }


def test_identical_metadata_checks_once_without_mutating_input(monkeypatch):
    check = Mock(wraps=Draft202012Validator.check_schema)
    monkeypatch.setattr(Draft202012Validator, "check_schema", check)
    original = schema()
    before = deepcopy(original)
    _check_tool_schema(original)
    # Dictionary insertion order is not a different schema.
    _check_tool_schema(dict(reversed(list(original.items()))))
    check.assert_called_once()
    assert original == before
    original["properties"]["count"]["maximum"] = 1
    _check_tool_schema(original)
    assert check.call_count == 2
    _check_tool_schema(before)
    assert check.call_count == 2


def test_invalid_schemas_are_never_cached(monkeypatch):
    check = Mock(wraps=Draft202012Validator.check_schema)
    monkeypatch.setattr(Draft202012Validator, "check_schema", check)
    for _ in range(2):
        with pytest.raises(SchemaError):
            _check_tool_schema({"type": "not-a-json-schema-type"})
    assert check.call_count == 2
    assert _check_schema_json.cache_info().currsize == 0


def test_cache_is_bounded_and_does_not_retain_large_schemas():
    for maximum in range(257):
        _check_tool_schema(schema(maximum))
    assert _check_schema_json.cache_info().currsize == 256
    before = _check_schema_json.cache_info()
    _check_tool_schema({"type": "object", "description": "x" * 65537})
    assert _check_schema_json.cache_info() == before
    with pytest.raises(ValueError):
        _check_tool_schema({"maximum": float("nan")})


def test_discovery_rechecks_changed_metadata_and_validates_every_argument():
    class Services:
        metadata = schema()

        async def list_tools(self, cursor=None):
            assert cursor is None
            return ToolPage((ToolDefinition("list_engines", "Roster", self.metadata, True),))

    async def exercise():
        services = Services()
        interpreter = CommandInterpreter(None, None, services=services)
        first = await interpreter._discover()
        second = await interpreter._discover()
        assert _check_schema_json.cache_info().hits == 1
        valid = ToolCall("valid", "list_engines", '{"count": 5}')
        invalid = ToolCall("invalid", "list_engines", '{"count": 11}')
        assert interpreter._validate(valid, second).arguments == {"count": 5}
        with pytest.raises(ValueError):
            interpreter._validate(invalid, second)
        services.metadata["properties"]["count"]["maximum"] = 2
        changed = await interpreter._discover()
        with pytest.raises(ValueError):
            interpreter._validate(valid, changed)
        # Earlier discovery snapshots remain independent of changed metadata.
        assert interpreter._validate(valid, first).arguments == {"count": 5}
        services.metadata["properties"]["count"]["type"] = "invalid"
        with pytest.raises(SchemaError):
            await interpreter._discover()

    asyncio.run(exercise())
