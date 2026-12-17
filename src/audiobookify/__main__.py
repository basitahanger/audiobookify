"""Allow running the application with ``python -m audiobookify``."""

import sys

from audiobookify.main import main

if __name__ == "__main__":
    sys.exit(main())
