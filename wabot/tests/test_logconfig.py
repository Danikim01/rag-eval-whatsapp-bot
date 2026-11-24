import logging
from logging.handlers import RotatingFileHandler

from wabot.logconfig import DEFAULT_BACKUPS, DEFAULT_MAX_BYTES, configure_logging


def fresh_logger(name):
    logger = logging.getLogger(name)
    logger.handlers.clear()
    return logger


def test_without_log_file_only_stream_handler():
    logger = fresh_logger("t_nofile")
    configure_logging({}, logger)
    assert len(logger.handlers) == 1
    assert not isinstance(logger.handlers[0], RotatingFileHandler)


def test_log_file_adds_rotating_handler_with_defaults(tmp_path):
    logger = fresh_logger("t_file")
    configure_logging({"WABOT_LOG_FILE": str(tmp_path / "w.log")}, logger)
    rotating = [h for h in logger.handlers if isinstance(h, RotatingFileHandler)]
    assert len(rotating) == 1
    assert rotating[0].maxBytes == DEFAULT_MAX_BYTES
    assert rotating[0].backupCount == DEFAULT_BACKUPS


def test_size_and_backups_come_from_env(tmp_path):
    logger = fresh_logger("t_env")
    env = {"WABOT_LOG_FILE": str(tmp_path / "w.log"), "WABOT_LOG_MAX_BYTES": "1000", "WABOT_LOG_BACKUPS": "2"}
    configure_logging(env, logger)
    rotating = next(h for h in logger.handlers if isinstance(h, RotatingFileHandler))
    assert rotating.maxBytes == 1000
    assert rotating.backupCount == 2


def test_configure_is_idempotent(tmp_path):
    logger = fresh_logger("t_idem")
    env = {"WABOT_LOG_FILE": str(tmp_path / "w.log")}
    configure_logging(env, logger)
    configure_logging(env, logger)
    assert len(logger.handlers) == 2
