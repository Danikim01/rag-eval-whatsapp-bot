import logging
from collections.abc import Mapping
from logging.handlers import RotatingFileHandler

FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
DEFAULT_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_BACKUPS = 3


def configure_logging(env: Mapping[str, str], logger: logging.Logger | None = None) -> None:
    logger = logger or logging.getLogger()
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    formatter = logging.Formatter(FORMAT)
    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    logger.addHandler(stream)
    path = env.get("WABOT_LOG_FILE")
    if path:
        rotating = RotatingFileHandler(
            path,
            maxBytes=int(env.get("WABOT_LOG_MAX_BYTES") or DEFAULT_MAX_BYTES),
            backupCount=int(env.get("WABOT_LOG_BACKUPS") or DEFAULT_BACKUPS),
        )
        rotating.setFormatter(formatter)
        logger.addHandler(rotating)
