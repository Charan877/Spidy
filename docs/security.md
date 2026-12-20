# Security Architecture

## Secret Storage
- OAuth refresh tokens and access tokens are encrypted with **Windows DPAPI** (`src/spidy/security/dpapi.py`) bound to the current Windows user account.
- Encrypted token files are stored under `data/tokens/` — completely separate from SQLite (`data/spidy.db`) and conversational memory.
- If DPAPI encryption fails, SPIDY raises `SecretStorageError` instead of falling back to plaintext storage.

## Memory & Log Isolation
- `MemoryService` checks incoming facts and episodic events with `contains_secret()` and rejects detected API keys, OAuth client secrets, and bearer tokens.
- Logging runs through a `_RedactingFilter` that replaces detected secret patterns with `[REDACTED]`.

## Permissions & Tool Safety
- Every tool carries a `RiskLevel` (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`).
- Any tool above `LOW` risk requires explicit approval from an attached `ApprovalGate`. If no gate is attached or approval is denied, execution is blocked.
- Destructive actions never default to silent execution.

## Google OAuth Least Privilege
- Uses the official **OAuth 2.0 Desktop App** flow with **PKCE (S256)** and CSRF `state` verification on loopback `http://127.0.0.1:<random_port>/callback`.
- Requests read-only scopes first (`calendar.readonly`, `gmail.readonly`).
- Never silently picks an ambiguous account when multiple accounts are connected.

## Reporting Vulnerabilities
Do not post API keys, tokens, or personal credentials in public issues. Open a private report with reproduction steps and affected module names.
