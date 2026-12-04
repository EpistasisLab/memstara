// When a corpus selection test fails, compare the hypothesis and reporting skill IDs in this
// fixture with the current bindings returned by the backend.
// Explicit current corpus profiles for isolated UI tests; no patient data.
export const corpusSkillBindings={
  "profiles": {
    "hiv": {
      "label": "HIV / Addiction knowledge corpus",
      "hypothesis": [
        "addiction-psychiatric-substance-use-v2-AI",
        "sdoh-v2-AI",
        "hiv-all-domains-v2-AI",
        "hiv-immunology-medication-v2-AI"
      ],
      "report": [
        "shared-hiv",
        "shared-addiction"
      ]
    },
    "heart_failure": {
      "label": "HeartFailure knowledge corpus",
      "hypothesis": [
        "heart-failure-cardiovascular",
        "heart-failure-metabolic-renal",
        "heart-failure-lifestyle-social"
      ],
      "report": [
        "shared-heart-failure-cardiovascular",
        "shared-heart-failure-comorbidity"
      ]
    },
    "general": {
      "label": "General research corpus / model knowledge",
      "hypothesis": [
        "hypothesis_general"
      ],
      "report": ["report_general"]
    }
  },
  "report_skills": ["shared-hiv", "shared-addiction", "report_general"],
  "default": "hiv",
  "research": {
    "hiv": "hiv",
    "heart": "heart_failure"
  }
};
