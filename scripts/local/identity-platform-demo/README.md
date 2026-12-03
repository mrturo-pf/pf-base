# Local Identity Platform demo

A static, local-only Google Sign-In harness for IMP-022. It obtains a short-lived Identity Platform ID token and displays sanitized claims locally so the canonical `sub`, email, `email_verified`, `auth_time`, and expiry can be verified before JIT provisioning.

## Prerequisites

- Identity Platform Google provider enabled in project `coreassistant-474022`.
- `localhost` listed as an authorized domain for the web provider.
- A Firebase web app configuration for the same project.
- The legacy owner must sign in with the approved Google account.

## Configure

1. In Google Cloud/Firebase project settings, obtain the web app configuration.
2. Copy the example configuration:

   ```bash
   cp config.example.js config.js
   ```

3. Edit only `config.js` and fill `apiKey` and `appId`.
4. Never commit `config.js`; it is ignored locally.

The Firebase web API key and app ID are client identifiers. Do not put service-account keys, database URLs, passwords, or ID tokens in this directory.

## Run

From this directory:

```bash
python3 -m http.server 5173
```

Open:

```text
http://localhost:5173
```

Click **Sign in with Google**. The page shows the claims locally and allows copying the short-lived ID token for a one-off local provisioning test. It does not send the token to a server or persist it.

## JIT provisioning test

After sign-in, click **Refresh ID token**, then **Copy token locally**. Store it only in the git-ignored `pf-db` token file:

```bash
cd ../../../../modules/pf-db
umask 077
printf "PF_IDENTITY_TOKEN='%s'\\n" "$(pbpaste)" > secrets/user_identity_token.env
uv run python scripts/provision_legacy_owner.py
rm -f secrets/user_identity_token.env
```

The provisioning script reads `secrets/user_identity_token.env` by default and rejects files that are group/world-readable. It also accepts a temporary `PF_IDENTITY_TOKEN` environment override.

Do not paste the token into chat, Git, Postman environments, or logs.
