# To trace how this module is used, follow its import in export_files.py.
"""Presentation-only removal of developer matcher diagnostics. Never edit storage."""
import json
import re

_PRIVATE = re.compile(r'similarity|cosine|selection_search|selected_feature_mappings', re.I)
_MATCH_TOOLS = {'match', 'match_many', 'match_features', 'match_concepts', 'match_concept'}


def public_evidence(value):
    # An export often repeats the same result/narrative in several collections.
    # Keep memoization local to this projection, never in a process-global cache.
    memo = {}

    def project(item):
        if isinstance(item, (dict, list, str)):
            identity = id(item)
            if identity in memo:
                return memo[identity]
        if isinstance(item, dict):
            matcher = (item.get('kind') == 'matcher' or 'matcher' in str(item.get('server', '')).lower()
                       or str(item.get('tool', '')).rsplit('.', 1)[-1] in _MATCH_TOOLS)
            result = {k: project(v) for k, v in item.items() if not _PRIVATE.search(k)
                      and not (matcher and k in {'arguments', 'result', 'input', 'output'})}
        elif isinstance(item, list):
            result = [project(v) for v in item]
        elif isinstance(item, str):
            # Preserve unchanged JSON strings byte-for-byte; no unnecessary parsing.
            if not _PRIVATE.search(item) and 'matcher' not in item:
                result = item
            else:
                result = None
                if item.lstrip().startswith(('{', '[')):
                    try:
                        parsed = json.loads(item)
                        if isinstance(parsed, (dict, list)):
                            # Parsed objects have a shorter lifetime than the memo;
                            # use a separate projection to avoid recycled object IDs.
                            result = json.dumps(public_evidence(parsed), ensure_ascii=False)
                    except ValueError:
                        pass
                if result is None:
                    result = '\n'.join(line for line in item.split('\n') if not _PRIVATE.search(line))
        else:
            return item
        memo[id(item)] = result
        return result

    return project(value)
