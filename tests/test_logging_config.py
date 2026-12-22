import importlib
import logging
from logging.handlers import TimedRotatingFileHandler

from google_calendar_poster import config


def test_retrieve_logger_bounds_file_handlers_but_not_console(
    tmp_path, monkeypatch
):
    log = logging.getLogger("google_calendar_poster")
    previous_handlers = list(log.handlers)
    for handler in previous_handlers:
        log.removeHandler(handler)

    log_paths = {
        "DEBUG_LOG_FILE": tmp_path / "debug.log",
        "INFO_LOG_FILE": tmp_path / "info.log",
        "ERR_LOG_FILE": tmp_path / "error.log",
    }
    for name, path in log_paths.items():
        monkeypatch.setattr(config, name, str(path))

    try:
        cli = importlib.import_module("google_calendar_poster.cli")
        for name, path in log_paths.items():
            monkeypatch.setattr(cli, name, str(path))

        for handler in list(log.handlers):
            log.removeHandler(handler)
            handler.close()

        configured_logger = cli.retrieve_logger()

        file_handlers = [
            handler
            for handler in configured_logger.handlers
            if isinstance(handler, TimedRotatingFileHandler)
        ]
        console_handlers = [
            handler
            for handler in configured_logger.handlers
            if isinstance(handler, logging.StreamHandler)
            and not isinstance(handler, logging.FileHandler)
        ]

        assert len(configured_logger.handlers) == 4
        assert len(file_handlers) == 3
        assert {handler.baseFilename for handler in file_handlers} == {
            str(path) for path in log_paths.values()
        }
        assert all(handler.when == "D" for handler in file_handlers)
        assert all(handler.interval == 604_800 for handler in file_handlers)
        assert all(handler.maxBytes == 10 * 1024 * 1024 for handler in file_handlers)
        assert all(handler.backupCount == 3 for handler in file_handlers)

        assert len(console_handlers) == 1
        assert not hasattr(console_handlers[0], "maxBytes")
    finally:
        for handler in list(log.handlers):
            log.removeHandler(handler)
            handler.close()
        for handler in previous_handlers:
            log.addHandler(handler)
