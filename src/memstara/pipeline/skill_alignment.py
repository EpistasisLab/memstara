# To trace how this module is used, follow its import in feature_audit.py.
"""Evidence-limited review of each concept and fitted feature against the assigned skill."""

import re


# These describe the named research perspectives. Absence of a term is not a
# medical exclusion: the evidence may still support a complementary predictor.
PSYCHIATRIC = (
    r"psychiatr\w*|mental disorder|major depression|melancholic depression|depressive disorder|"
    r"depressive episode|depressed mood|bipolar|mood disorder|anxiety|panic|schizophren\w*|psychos\w*|"
    r"psychotic|posttraumatic|ptsd|amnestic disorder"
)
SUBSTANCE = (
    r"substance (?:use|abuse|dependence)|addict\w*|alcohol\w*|cannabis|cocaine|nicotine|opioid|opiate|"
    r"tobacco|illicit drug|drug dependence|drug abuse"
)
HIV_DRUG = (
    r"antiretroviral\w*|hiv (?:protease|integrase|reverse transcriptase)|abacavir|atazanavir|darunavir|"
    r"efavirenz|lamivudine|raltegravir|ritonavir|saquinavir|stavudine|amprenavir|tenofovir|dolutegravir|"
    r"zidovudine"
)
SOCIAL = (
    r"housing|homeless\w*|food insecur\w*|educat\w*|employ\w*|income|poverty|insurance|social support|transportation"
)

TOPICS = {
    "addiction-psychiatric": ("psychiatric disorders", PSYCHIATRIC),
    "addiction-substance-use": ("substance use", SUBSTANCE),
    "hiv-psychiatric-or-substance-use": ("psychiatric disorders or substance use", PSYCHIATRIC + "|" + SUBSTANCE),
    "hiv-medication-treatment-pathways": ("HIV medication and treatment", HIV_DRUG),
    "addiction-sdoh": ("social determinants of health", SOCIAL),
}


def topic_match(pattern, text):
    match = re.search(r"\b(?:" + pattern + r")\b", text.replace("_", " "), re.I)
    return match.group() if match else ""


def assessment(
    skill,
    concept,
    column,
    *,
    meaning,
    fitted,
    source_verified,
    source_claim,
    validated_path,
    measurement,
    skill_prompt,
    target,
    quote,
):
    pair = f"Concept '{concept or '(missing)'}'; feature '{column or '(missing)'}'."
    if not (concept and column and fitted):
        return f"Insufficient evidence. {pair} A complete concept and verified model input are required."
    if column == target:
        return f"Conflict. {pair} The feature is the prediction target."
    if skill == "hiv-no-knowledge":
        if source_claim:
            return f"Conflict with No Knowledge. {pair} An OKF reference was recorded for this proposal or mapping."
        return (
            f"Consistent with No Knowledge in the saved mapping. {pair} "
            "No OKF claim recorded; internal reasoning is unobservable."
        )
    evidence = (
        "Concept verified in the saved OKF packet."
        if source_verified
        else "Concept origin lacks a verified OKF packet."
    )
    path = "A source-validated path is recorded." if validated_path else "No source-validated path for this pair."
    if skill in TOPICS:
        topic, pattern = TOPICS[skill]
        c = topic_match(pattern, concept)
        f = topic_match(pattern, column + " " + (meaning or ""))
        if skill == "addiction-substance-use" and re.match(r"DX__F1[0-9](?:\.|__|$)|CAT__(?:ALCOHOL|ILL_DRUG)", column):
            f = f or column.split("__")[1]
        if skill == "hiv-medication-treatment-pathways" and column.startswith("MED__"):
            ingredient = column.removeprefix("MED__").replace("_", " ").strip()
            named = ingredient and re.search(r"(?<!\w)" + re.escape(ingredient) + r"(?!\w)", quote, re.I)
            direct = bool(source_verified and named)
            path += (
                " The verified concept quotation names this medication."
                if direct
                else " This medication name is not corroborated by the verified concept quotation."
            )
            path += " A medication record alone cannot establish use, adherence or a treatment pathway."
        if c and f:
            verdict = "Both labels support the skill topic"
        elif c or f:
            verdict = "Partial topic support"
        else:
            verdict = "Topic support not established"
        why = f"{topic}: concept cue '{c}'." if c else f"No explicit {topic} cue in the concept."
        why += f" Feature cue '{f}'." if f else f" The feature label does not establish a direct {topic} measure."
        if skill == "addiction-substance-use" and column.startswith("MED__"):
            why += " A medication record alone does not establish substance misuse or dependence."
        return f"{verdict}. {pair} {why} Measurement: {measurement}. {evidence} {path}"
    if skill in {"hiv-okf-whole-graph", "hiv-okf-whole-graph-v3", "hypothesis_general"}:
        verdict = "Source grounding supported" if source_verified else "Insufficient source evidence"
        return (
            f"{verdict}. {pair} Broad research scope; {evidence} Feature measurement: {measurement}. "
            f"{path} Search coverage is unverified."
        )
    # For a custom or historical skill, use only instructions frozen in this
    # execution. A mention can occur in an exclusion, so it cannot prove fit.
    if skill_prompt:

        def mentioned(label):
            return bool(re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", skill_prompt, re.I))

        feature_label = column.split("__")[-1]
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
