#!/usr/bin/env python3
"""Run UNFOLD's built-in, read-only health scorecard."""
import sys
from app.observability.system_doctor import main

if __name__ == "__main__":
    sys.exit(main())
