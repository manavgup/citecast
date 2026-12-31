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
