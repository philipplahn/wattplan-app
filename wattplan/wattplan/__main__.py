"""Starts the service: `python -m wattplan`."""

import argparse
import copy
import logging
import logging.config
import os
import sys
import time
from pathlib import Path

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from wattplan import __version__
from wattplan.app import create_app
from wattplan.options import OptionsError, load_options, parse_options
from wattplan.supervisor import BrokerFinder

log = logging.getLogger("uvicorn.error")
NOBODY = 65534

LOGGING = copy.deepcopy(LOGGING_CONFIG)
LOGGING["formatters"]["default"] |= {
    "fmt": "%(asctime)s %(levelprefix)s %(message)s",
    "datefmt": "%Y-%m-%d %H:%M:%S",
    "use_colors": False,
}


def drop_privileges() -> None:
    """Only root may read the options file in the container. Nothing after that needs root."""
    if os.geteuid() == 0:
        os.setgroups([])
        os.setgid(NOBODY)
        os.setuid(NOBODY)


def main() -> int:
    parser = argparse.ArgumentParser(prog="wattplan")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--options", type=Path, default=Path("/data/options.json"))
    args = parser.parse_args()
    logging.config.dictConfig(LOGGING)

    token = os.environ.get("SUPERVISOR_TOKEN")
    try:
        if token or args.options.exists():
            options = load_options(args.options)
        else:
            log.info("No options file, using the defaults")
            options = parse_options({})
    except OptionsError as err:
        for problem in err.problems:
            log.error("Invalid option. %s", problem)
        log.error("WattPlan does not start until this is fixed on the Configuration tab")
        return 1
    if options.ignored:
        log.warning("Ignoring unknown options: %s", ", ".join(options.ignored))
    os.environ["TZ"] = options.settings.timezone  # for the times in the log
    time.tzset()
    drop_privileges()

    log.info("WattPlan %s", __version__)
    uvicorn.run(
        create_app(options.settings, options.sensors, BrokerFinder(token, options.manual_broker)),
        host=args.host,
        port=args.port,
        log_config=LOGGING,
        access_log=False,  # the watchdog asks all the time, and problems are logged anyway
        timeout_graceful_shutdown=3,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
