---
goal: Select the final input features for this hypothesis from the completed semantic matches.
---
**Read the list.** The controller provides a list of measurement names to choose from (`candidates`). Each name appears once.

**Choose the measurements.** For each item, ask: “What does it measure, and would that information help test this hypothesis?” Use the perspective of the assigned hypothesis skill, the outcome being predicted and the study objective if one is provided. Choose the most relevant items from the list. There is no set number to choose.

**Submit your choices.** Copy the selected names into `columns` exactly as listed and call `submit_final_features` once.
