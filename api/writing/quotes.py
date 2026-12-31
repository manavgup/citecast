"""Finds a quote in the text it is said to come from (ES-05 section 3)."""


def locate(quote: str, text: str) -> tuple[int, int] | None:
    """Where the quote is: its first character, and the one after its last. None if it is not there.

    Spaces, line breaks, hyphens at a line end and typographic marks may differ. Nothing else may.
    """
    raise NotImplementedError
