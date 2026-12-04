"""Identify an installed OKF corpus and its canonical document addresses."""

# Human-readable directory names retain the original OKF domain and citation IDs.
HIV_SOURCE_DOMAINS = {
    "Addiction-KB-MetaPath": "addiction-kb",
    "Addiction KB MetaPath": "addiction-kb",
    "HIV-Suppression-Literature": "hiv-suppression",
    "HIV Suppression Literature": "hiv-suppression",
}


def okf_source_path(relative: str) -> str:
    folder, slash, rest = relative.partition("/")
    return HIV_SOURCE_DOMAINS.get(folder, folder) + slash + rest
