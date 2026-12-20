# SPIDY Desktop — Google Cloud OAuth Setup

SPIDY uses the official **OAuth 2.0 Desktop App** flow with **PKCE (S256)** and a loopback callback on `http://127.0.0.1:<random_port>/callback`.

## Steps in Google Cloud Console
1. Create or select a project at `https://console.cloud.google.com/`.
2. Enable APIs under **APIs & Services → Library**:
   - **Google Calendar API**
   - **Gmail API**
3. Configure **APIs & Services → OAuth consent screen**:
   - User Type: **External**
   - Add your Google account(s) under **Test users** (up to 100 while in Testing mode).
   - Add least-privilege read-only scopes:
     - `openid`, `email`, `profile`
     - `https://www.googleapis.com/auth/calendar.readonly`
     - `https://www.googleapis.com/auth/gmail.readonly`
4. Create credentials under **APIs & Services → Credentials → OAuth client ID**:
   - Application type: **Desktop app**
   - Save the downloaded JSON to `credentials/google_oauth_client.json`
   - **Or** set `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` in `.env`.

## Service Restrictions
- **Google Keep:** No public consumer API (Workspace Enterprise only).
- **Google Photos:** Broad library read scopes were removed in March 2025; only user-selected media via the Photos Picker API is supported.
