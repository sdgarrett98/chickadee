# Privacy and security

This repository is a public simulation. Keep it in a separate checkout from any household installation. Never copy real conversations, configuration, credentials, calendars, contacts, database files, logs, reports or backups into it. Even a private branch in a public repository can disclose data. Use fictional details in issues, screenshots and tests.

After reviewing the hook, enable it in this clone with `git config --local core.hooksPath .githooks`. Run `python3 -I privacy.py` and inspect the full staged diff before every push. The script checks staged blobs against the explicit paths in .gitignore and flags some common credentials and personal data patterns. It cannot recognize all identifiers or secrets. Hooks can be skipped. Remote API writes bypass them and require a separate preflight on the exact proposed files. CI runs after publication.

If a secret is exposed, revoke or rotate it immediately. Contact the maintainer privately to coordinate removal from history and other copies. Never post sensitive material in a public report.
