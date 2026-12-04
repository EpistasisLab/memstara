"""Run the packaged preparation recipe with the shared table transformer."""
from pathlib import Path
from .table import main

if __name__ == "__main__":
    raise SystemExit(main(Path(__file__).with_suffix(".json")))
