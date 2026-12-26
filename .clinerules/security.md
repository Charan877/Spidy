# SPIDY Security & Git Protection Rules

## 1. Secrets & Credentials Protection
- **CRITICAL**: Never print, expose, log, or commit API keys, tokens, credentials, or secret values (OpenRouter keys, ElevenLabs keys) into documentation, logs, code, or chat responses.
- Use `config.json` for local configuration (gitignored) and reference `config.example.json` for templates.

## 2. Git Discipline & Protection
- Preserve all existing Git modifications and untracked files.
- **NEVER** reset, stash, discard, or overwrite user work.
- **NEVER** commit or push without explicit user approval.

## 3. Project Isolation
- Root: `D:\AI_Coding_Agent\SPIDY_VOICE`
- Strictly decoupled from MaterialIQ. Never access or modify MaterialIQ files or Android configurations.
