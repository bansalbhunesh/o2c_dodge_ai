import logging


_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys())


class StructuredFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        extras = []
        for key in sorted(record.__dict__.keys()):
            if key in _RESERVED or key.startswith("_"):
                continue
            extras.append(f"{key}={record.__dict__[key]}")
        return f"{message} | {' '.join(extras)}" if extras else message



def configure_logging() -> None:
    root = logging.getLogger()
    if root.handlers:
        return

    handler = logging.StreamHandler()
    handler.setFormatter(
        StructuredFormatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    )
    root.addHandler(handler)
    root.setLevel(logging.WARNING)

    logging.getLogger("app").setLevel(logging.INFO)
    logging.getLogger("uvicorn").setLevel(logging.INFO)
