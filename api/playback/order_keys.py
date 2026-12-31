"""Text keys that keep a playlist in order. PostgreSQL compares them byte by byte."""

DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
MIDDLE = DIGITS[len(DIGITS) // 2]


def first_keys(count: int) -> list[str]:
    """Keys for a new playlist. Each ends in a middle digit, so there is room on both sides."""
    width = 1
    while len(DIGITS) ** width < count:
        width += 1

    def key(number: int) -> str:
        digits = ""
        for _ in range(width):
            number, rest = divmod(number, len(DIGITS))
            digits = DIGITS[rest] + digits
        return digits + MIDDLE

    return [key(number) for number in range(count)]


def key_between(before: str | None, after: str | None) -> str:
    """A key that sorts between two others. None means the start or the end of the playlist."""
    low, high = before or "", after
    if high is not None and low >= high:
        raise ValueError("The keys are not in order.")
    if high is not None and high.endswith(DIGITS[0]):
        raise ValueError("There may be no room before a key that ends in the lowest digit.")
    key = ""
    while True:
        place = len(key)
        bottom = DIGITS.index(low[place]) if place < len(low) else 0
        top = DIGITS.index(high[place]) if high is not None and place < len(high) else len(DIGITS)
        if top - bottom > 1:
            # Never the lowest digit, so there is always room before this key.
            return key + DIGITS[(bottom + top) // 2]
        key += DIGITS[bottom]
        if bottom < top:
            high = None  # the key now sorts before it, whatever comes next


def keys_between(before: str | None, after: str | None, count: int) -> list[str]:
    """Several keys in order, kept short by splitting the gap in half each time."""
    if count == 0:
        return []
    middle = key_between(before, after)
    left = (count - 1) // 2
    return [
        *keys_between(before, middle, left),
        middle,
        *keys_between(middle, after, count - 1 - left),
    ]
