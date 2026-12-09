"""Cryptographic token generation and hashing for sessions and invitations.

Plaintext secrets are returned once to the caller and never persisted; MariaDB
stores only SHA-256 digests.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

TOKEN_BYTES = 32


def generate_token() -> tuple[str, bytes]:
    """Return ``(plaintext_token, sha256_digest)``."""
    plaintext = secrets.token_urlsafe(TOKEN_BYTES)
    return plaintext, hash_token(plaintext)


def hash_token(plaintext: str) -> bytes:
    """Return the 32-byte SHA-256 digest of a non-empty token string."""
    if not isinstance(plaintext, str) or not plaintext:
        raise ValueError("Token must be a non-empty string.")
    return hashlib.sha256(plaintext.encode("utf-8")).digest()


def tokens_match(plaintext: str, expected_digest: bytes) -> bool:
    """Constant-time comparison between a presented token and its stored digest."""
    if not isinstance(plaintext, str) or not plaintext:
        return False
    return hmac.compare_digest(hash_token(plaintext), expected_digest)
