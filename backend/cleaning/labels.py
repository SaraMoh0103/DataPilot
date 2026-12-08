"""The words the user sees for each cleaning action. The keys are internal identifiers and never shown."""

ACTION_LABELS = {
    "impute_mean": "Calculate the mean (average) and fill the gaps",
    "impute_median": "Calculate the median (middle value) and fill the gaps",
    "impute_mode": "Fill the gaps with the most common value",
    "fill_unknown": 'Fill the gaps with "Unknown"',
    "replace_custom": "Replace with a specific value",
    "drop_column": "Remove the column",
    "drop_duplicates": "Remove duplicate rows",
    "standardize_text": "Standardize the spelling",
    "convert_type": "Convert to the right type",
    "replace_placeholders": "Treat placeholders (N/A, -) as empty",
    "cap_iqr": "Limit values to the normal range",
    "remove": "Remove these rows",
    "set_null": "Make these values empty",
    "flag": "Mark for review",
    "keep": "Leave as is",
}
