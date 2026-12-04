"""Bilingual source notes for the historical methods review."""
import json
from pathlib import Path

items = json.loads(Path(__file__).with_suffix(".json").read_text())
