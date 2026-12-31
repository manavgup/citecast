"""Password hashes, using scrypt from the standard library."""

import base64
import hashlib
import hmac
import secrets

COST, BLOCK, PARALLEL = 2**15, 8, 1


def _scrypt(password: str, salt: bytes) -> bytes:
    memory = 2 * 128 * COST * BLOCK * PARALLEL
    return hashlib.scrypt(password.encode(), salt=salt, n=COST, r=BLOCK, p=PARALLEL, maxmem=memory)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return ".".join(base64.b64encode(part).decode() for part in (salt, _scrypt(password, salt)))


def matches(password: str, stored: str) -> bool:
    salt, expected = (base64.b64decode(part) for part in stored.split("."))
    return hmac.compare_digest(_scrypt(password, salt), expected)
