# Configuration is selected at container startup. Look in configure.py to see how the per-service
# settings file was produced.
"""Load only this service's generated settings and replace the entrypoint process."""

import json
import os
import sys
from pathlib import Path

settings = json.loads(Path("/settings/settings.json").read_text())
os.environ.update(settings)
# Replace the wrapper process so container stop signals reach the service directly.
os.execvp(sys.argv[1], sys.argv[1:])
