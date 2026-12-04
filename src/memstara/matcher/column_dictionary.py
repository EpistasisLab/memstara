"""Validate optional, declarative column metadata at research registration."""

from .vocab import VOCABULARIES


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def validate(value):
    if not isinstance(value, dict) or set(value) - {"separator", "prefixes", "fields", "explicit_codes"}:
        raise ValueError("Unsupported column_dictionary structure")
    if not value:
        return {}
    separator = value.get("separator")
    prefixes = value.get("prefixes", {})
    fields = value.get("fields", {})
    codes = value.get("explicit_codes", [])
    if (
        not _text(separator)
        or not isinstance(prefixes, dict)
        or not isinstance(fields, dict)
        or not isinstance(codes, list)
    ):
        raise ValueError("Expected a column separator, prefix and field maps, and a list of code declarations")
    for name, field in fields.items():
        if not _text(name) or not isinstance(field, dict) or not all(_text(field.get(k)) for k in ("type", "label")):
            raise ValueError("Each column field needs a name, type and label")
    for prefix, rule in prefixes.items():
        if not _text(prefix) or not isinstance(rule, dict) or not _text(rule.get("type")):
            raise ValueError("Each column prefix needs a name and type")
        kind = rule.get("kind")
        if kind == "code" and _text(rule.get("vocabulary")) and rule["vocabulary"] in VOCABULARIES:
            continue
        if kind == "named" and _text(rule.get("suffix")):
            continue
        labels = rule.get("labels", {})
        if kind == "category" and isinstance(labels, dict) and all(_text(k) and _text(v) for k, v in labels.items()):
            continue
        raise ValueError(f"Invalid rule for column prefix {prefix!r}")
    for rule in codes:
        if not isinstance(rule, dict) or not all(
            _text(rule.get(k)) for k in ("prefix", "display", "subcode_separator")
        ):
            raise ValueError("Invalid explicit code declaration")
        if prefixes.get(rule["prefix"], {}).get("kind") != "code":
            raise ValueError("Explicit codes must refer to a declared code prefix")
        markers = rule.get("markers")
        if not isinstance(markers, list) or not markers or not all(_text(m) for m in markers):
            raise ValueError("Explicit code markers must be a nonempty list of names")
    return {"separator": separator, "prefixes": prefixes, "fields": fields, "explicit_codes": codes}
