import json
import logging
import sys
from datetime import UTC, datetime


class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "ts": datetime.now(UTC).isoformat(),
                "level": record.levelname,
                "service": "soar-service",
                "event": record.getMessage(),
                **getattr(record, "context", {}),
            },
            allow_nan=False,
        )


def configure(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JSONFormatter())
    logging.basicConfig(handlers=[handler], level=level, force=True)


def event(name: str, **context: object) -> None:
    logging.getLogger("soar").info(name, extra={"context": context})
