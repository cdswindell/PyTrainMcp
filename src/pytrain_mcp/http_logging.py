"""Keep successful HTTPX request diagnostics behind the host's debug setting."""

import logging


class _SuccessfulRequestFilter(logging.Filter):
    def filter(self, record):
        if (
            record.levelno == logging.INFO
            and record.msg == 'HTTP Request: %s %s "%s %d %s"'
            and isinstance(record.args, tuple)
            and len(record.args) == 5
            and isinstance(record.args[3], int)
            and 200 <= record.args[3] < 400
        ):
            return logging.getLogger().isEnabledFor(logging.DEBUG)
        return True


_FILTER = _SuccessfulRequestFilter()


def configure_http_logging():
    """Idempotently filter request successes while preserving failures and host handlers."""
    for name in ("httpx", "httpx2"):
        logging.getLogger(name).addFilter(_FILTER)
