"""Declarative catalog of supplied skills. The generic roles run independently of the supplied studies."""
import json
from importlib.resources import files

CATALOG = json.loads(files("memstara").joinpath("study_skills.json").read_text(encoding="utf-8"))
