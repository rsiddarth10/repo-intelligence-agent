"""How the web page starts a command: `python -m repointel --arguments <JSON file>`."""

import json
import signal
import sys
from pathlib import Path

from repointel.cli import app


def stop(*_: object) -> None:
    sys.exit(1)  # unlike the default, this runs the cleanup on the way out


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    if len(sys.argv) == 3 and sys.argv[1] == "--arguments":
        # In a file, because Windows limits the length of a command line.
        sys.argv[1:] = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    app()
