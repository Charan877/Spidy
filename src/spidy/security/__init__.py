"""Centralized security primitives: Windows DPAPI, secret redaction, safe .env parsing."""

from .dpapi import SecretStorageError, dpapi_protect, dpapi_unprotect
from .env_loader import is_placeholder, read_env_file
from .redaction import contains_secret, redact_secrets

__all__ = [
    "SecretStorageError",
    "contains_secret",
    "dpapi_protect",
    "dpapi_unprotect",
    "is_placeholder",
    "read_env_file",
    "redact_secrets",
]
