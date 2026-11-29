"""Allow running via `python3 -m jime_reader`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
