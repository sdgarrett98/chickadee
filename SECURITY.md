# Privacy and security

The public installer keeps single-user records outside the source tree. Keep it in a separate checkout from any household installation. Never copy real conversations, configuration, credentials, calendars, contacts, database files, logs, reports or backups into it. Even a private branch in a public repository can disclose data. Use fictional details in issues, screenshots and tests.

After reviewing the hook, enable it in this clone with `git config --local core.hooksPath .githooks`. Run `python3 -I privacy.py` and inspect the full staged diff before every push. The script checks staged blobs against the explicit paths in .gitignore and flags some common credentials and personal data patterns. It cannot recognize all identifiers or secrets. Hooks can be skipped. Remote API writes bypass them and require a separate preflight on the exact proposed files. CI runs after publication.

If a secret is exposed, revoke or rotate it immediately. Contact the maintainer privately to coordinate removal from history and other copies. Never post sensitive material in a public report.

## Local trust boundary

The install directory uses owner-only permissions. SQLite and backup files are plaintext. Other programs running as your user can access them. Use disk encryption and keep this directory out of shared or cloud-synced folders. Private adapters are excluded from the public source. No automatic account discovery or telemetry is provided.

Setup uses the Python package index. Checks and updates request a fixed public manifest and allowlisted release paths over HTTPS. No credentials, database content or configuration are included in those requests. The remote host can see connection metadata. Local model use is optional. The release digest must come from a trusted source. A reviewed update runs with your account privileges.
