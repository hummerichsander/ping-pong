"""`python -m app` is the same as `python -m app.cli`."""

import sys

from app.cli import main

sys.exit(main())
