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
    EMAIL_ADDRESS,
    EMAIL_ERR_FILE,
    EMAIL_PASSWORD,
    ERR_LOG_FILE,
    INFO_LOG_FILE,
)


def retrieve_logger() -> logging.Logger:
    """Configure and return the application's console and file logger."""
    log_obj = MyLogger(logger_name="google_calendar_poster")
    log_obj.add_handler(level="INFO")
    rotation_options = {
        "rollover_interval": 7,
        "rollover_type": "D",
        "max_log_megabytes": 8,
        "max_log_files": 3,
    }
    log_obj.add_handler(
        level="DEBUG",
        filename=DEBUG_LOG_FILE,
        **rotation_options,
    )
    log_obj.add_handler(
        level="INFO",
        filename=INFO_LOG_FILE,
        **rotation_options,
    )
    log_obj.add_handler(
        level="ERROR",
        filename=ERR_LOG_FILE,
        **rotation_options,
    )
    return log_obj.retrieve_logger()


log = retrieve_logger()


def main(dry_run: bool = False, force: bool = False) -> None:
    """Run one Calendar Alignment cycle."""
    application.run(log, dry_run, force)


def cli() -> None:
    """Parse command-line options and run one Calendar Alignment cycle."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List Calendar Alignment changes without modifying Google Calendar.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Apply the changes even when they exceed the delete limit.",
    )
    args = parser.parse_args()
    if not args.dry_run and not (EMAIL_ADDRESS and EMAIL_PASSWORD):
        # Without both settings, a failed run could not be reported.
        parser.error("set EMAIL_ADDRESS and EMAIL_PASSWORD in config/.env")
    run_with_error_reporting(
        log,
        lambda: main(args.dry_run, args.force),
        partial(email_errors, password=EMAIL_PASSWORD),
        EMAIL_ADDRESS,
        EMAIL_ERR_FILE,
        INFO_LOG_FILE,
        __file__,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    cli()
