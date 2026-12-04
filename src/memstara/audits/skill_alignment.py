# To trace how this module is used, follow its import in feature_audit.py.
"""Evidence-limited review of each concept and fitted feature against the assigned skill."""

import re


def assessment(
    skill,
    concept,
    column,
    *,
    fitted,
    no_knowledge=False,
    source_verified,
    source_claim,
    measurement,
    skill_prompt,
    target,
):
    pair = f"Concept '{concept or '(missing)'}'; feature '{column or '(missing)'}'."
    if not (concept and column and fitted):
        return f"Insufficient evidence. {pair} A complete concept and verified model input are required."
    if column == target:
        return f"Conflict. {pair} The feature is the prediction target."
    if no_knowledge:
        if source_claim:
            return f"Conflict with No Knowledge. {pair} An external reference was recorded for this proposal or mapping."
        return (
            f"Consistent with No Knowledge in the saved mapping. {pair} "
            "No external source claim recorded; internal reasoning is unobservable."
        )
    evidence = (
        "Concept verified in the saved source evidence."
        if source_verified
        else "Concept origin lacks a verified source record."
    )
    if skill_prompt:

        def mentioned(label):
            return bool(re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", skill_prompt, re.I))

        feature_label = column
        return (
            f"Requires skill-specific review ({skill}). {pair} Exact mentions in frozen instructions: "
            f"concept={'yes' if mentioned(concept) else 'no'}, "
            f"feature label={'yes' if mentioned(feature_label) else 'no'}. "
            f"Mentions alone do not establish the intended relationship. Measurement: {measurement}. {evidence}"
        )
    return (
        f"Insufficient skill evidence ({skill}). {pair} No frozen instructions for the assigned skill. "
        f"Measurement: {measurement}."
    )
