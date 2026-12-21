"""HTTP diagnostics follow debug mode without hiding failed requests."""

import logging

import pytest

from pytrain_mcp.http_logging import configure_http_logging


@pytest.mark.parametrize("logger_name", ["httpx", "httpx2"])
@pytest.mark.parametrize("debug", [False, True])
def test_request_logging_preserves_failures_and_only_debug_shows_success(
    caplog, debug, logger_name
):
    logger = logging.getLogger(logger_name)
    original_filters = list(logger.filters)
    try:
        configure_http_logging()
        installed_filters = list(logger.filters)
        configure_http_logging()
        assert logger.filters == installed_filters
        with caplog.at_level(logging.DEBUG if debug else logging.INFO):
            for status in (200, 302, 400, 401, 429, 500):
                logger.info(
                    'HTTP Request: %s %s "%s %d %s"',
                    "POST",
                    "https://example.invalid",
                    "HTTP/1.1",
                    status,
                    "status",
                )
            logger.warning("connection warning")
        statuses = [record.args[3] for record in caplog.records if record.args]
        assert statuses == ([200, 302, 400, 401, 429, 500] if debug else [400, 401, 429, 500])
        assert caplog.records[-1].message == "connection warning"
    finally:
        logger.filters[:] = original_filters
