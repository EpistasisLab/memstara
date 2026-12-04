"""Route by the frozen knowledge condition. Each provider owns its reading and citation format."""

import json
import os
import re
from functools import cached_property
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path

# Read only the declarations at startup. The configure image can resolve paths
# without importing a reader or its runtime dependencies.
_DECLARATIONS = json.loads(Path(__file__).with_name("readers.json").read_text(encoding="utf-8"))
DEFAULT_MODE = os.environ.get("MEMSTARA_KNOWLEDGE_MODE") or _DECLARATIONS["default_mode"]


class InstalledReader:
    """Resolve the installed module after Memstara has initialized its registry."""

    def __init__(self, entry):
        self.entry = entry

    @cached_property
    def implementation(self):
        return self.entry.load()

    def __getattr__(self, name):
        return getattr(self.implementation, name)


PROVIDERS = {}
for name, declaration in _DECLARATIONS["readers"].items():
    reader = InstalledReader(EntryPoint(name=name, value=declaration["module"], group="memstara.knowledge_sources"))
    reader.bundle_env = declaration["bundle_env"]
    PROVIDERS[name] = reader


# Installed reader packages can contribute a provider module without modifying Memstara.
for plugin in entry_points(group="memstara.knowledge_sources"):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", plugin.name) or plugin.name in {*PROVIDERS, "none", "unknown", "all"}:
        raise ValueError(f"Invalid or duplicate knowledge source name: {plugin.name}")
    PROVIDERS[plugin.name] = InstalledReader(plugin)


def source_root(provider):
    path = os.environ.get(provider.bundle_env) if provider.external else None
    return Path(path) if path else None


def source_label(plan):
    mode = source_mode(plan)
    return mode if PROVIDERS[mode].external else "no_okf"


def source_mode(plan):
    plan = plan or {}
    if (plan.get("no_knowledge_condition") or plan.get("hypothesis_policy", {}).get("llm_only_exploration")
            or plan.get("knowledge_policy", {}).get("mode") == "no_okf"
            or plan.get("knowledge_policy", {}).get("retrieval_enabled") is False):
        return "llm_only"
    policy_mode = plan.get("knowledge_policy", {}).get("mode")
    mode = plan.get("knowledge_mode", policy_mode or DEFAULT_MODE)
    if not isinstance(mode, str) or mode not in PROVIDERS:
        raise ValueError(f"Unsupported discovery source: {mode!r}")
    return mode


def provider_for(plan):
    return PROVIDERS[source_mode(plan)]


def provider_for_args(args):
    return provider_for({"knowledge_mode": getattr(args, "knowledge_mode", DEFAULT_MODE),
                         "no_knowledge_condition": getattr(args, "ablate_okf", False)})


def freeze_reading_policy(state):
    provider_for(state).freeze_reading_policy(state)


def discovery_session(conn, run, plan, wave, book, system, ask, wait, *, read_source=None, registry=None):
    return provider_for(plan).discovery_session(conn, run, plan, wave, book, system, ask, wait,
                                               read_source=read_source, registry=registry)


def is_source_tool(name, server=None):
    return any(source.server and (server == source.server or name.startswith(source.server + "_"))
               for source in PROVIDERS.values())
