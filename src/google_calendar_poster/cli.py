#!/usr/bin/env python3

import argparse
import logging
from functools import partial

from python_tools.email_errors import email_errors
from python_tools.my_logger import MyLogger

from . import application
from .application import run_with_error_reporting
from .config import (
    DEBUG_LOG_FILE,
    EMAIL_ERR_FILE,
    EMAIL_PASSWORD_FILE,
    ERR_EMAIL,
    ERR_LOG_FILE,
    INFO_LOG_FILE,
)


def retrieve_logger() -> logging.Logger:
    """Configure and return the application's console and file logger."""
    log_obj = MyLogger(logger_name="google_calendar_poster")
    log_obj.add_handler(level="INFO")
    log_obj.add_handler(
        level="DEBUG",
        filename=DEBUG_LOG_FILE,
        rollover_interval=7,
        rollover_type="D",
        max_log_megabytes=10,
        max_log_files=3,
    )
    log_obj.add_handler(
        level="INFO",
        filename=INFO_LOG_FILE,
        rollover_interval=7,
        rollover_type="D",
        max_log_megabytes=10,
        max_log_files=3,
    )
    log_obj.add_handler(
        level="ERROR",
        filename=ERR_LOG_FILE,
        rollover_interval=7,
        rollover_type="D",
        max_log_megabytes=10,
        max_log_files=3,
    )
    return log_obj.retrieve_logger()


log = retrieve_logger()


def main(dry_run: bool = False) -> None:
    """Run one application synchronization cycle."""
    application.run(log, dry_run)


def cli() -> None:
    """Parse command-line options and run one synchronization cycle."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List synchronization changes without modifying Google Calendar.",
    )
    args = parser.parse_args()
    run_with_error_reporting(
        log,
        lambda: main(args.dry_run),
        partial(email_errors, pwd_file=EMAIL_PASSWORD_FILE),
        ERR_EMAIL,
        EMAIL_ERR_FILE,
        INFO_LOG_FILE,
        __file__,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    cli()
