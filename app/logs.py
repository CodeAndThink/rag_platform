"""Log lines carry the trace ID, so all steps of one question can be found together."""
from contextvars import ContextVar
import logging

trace_id: ContextVar[str] = ContextVar("trace_id", default="-")


class TraceFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.trace = trace_id.get()
        return True


def configure(level: str) -> None:
    """Show the log of this application only. Libraries keep their own settings."""
    handler = logging.StreamHandler()
    handler.addFilter(TraceFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s trace_id=%(trace)s %(message)s"))
    logger = logging.getLogger("app")
    logger.handlers = [handler]
    logger.setLevel(level.upper())
    logger.propagate = False
