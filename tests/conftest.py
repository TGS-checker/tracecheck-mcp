"""Keep tests off the default data directory."""

import os
from pathlib import Path

os.environ["TRACECHECK_DATA_DIR"] = str(Path(__file__).resolve().parent / ".data")
