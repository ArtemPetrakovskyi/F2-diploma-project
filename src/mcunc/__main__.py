"""``python -m mcunc`` -> CLI (CliController)."""

import multiprocessing

from mcunc.inbound.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
