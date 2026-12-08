MAX_QUESTION_CHARS = 500


def clean_question(text) -> str:
    if not isinstance(text, str):
        raise ValueError("Please type a question.")
    cleaned = " ".join(text.split())  # collapse newlines and repeated spaces
    if not cleaned:
        raise ValueError("Please type a question.")
    if len(cleaned) > MAX_QUESTION_CHARS:
        raise ValueError(f"Please keep the question under {MAX_QUESTION_CHARS} characters.")
    return cleaned