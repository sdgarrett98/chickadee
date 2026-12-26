# Setup and updates

## Guided setup

Paste this into ChatGPT or Claude. It also works as a checklist if you prefer to set up Chickadee yourself.

> Help me install the public local edition of https://github.com/sdgarrett98/chickadee using its current README and SETUP.md. Ask which OS I use and whether I already have a private installation. If I do, stop and keep it separate. Walk me through one step at a time. Check Python 3.10+, venv and pip. Use the default offline mode. Explain each command before I run it. Never request credentials, personal details, a home directory listing, config, logs, database files or chat transcripts. Keep my time zone input on my machine. Use fictional records to test persistence and have me report only PASS or the error type. Do not upload files, enable integrations, change shell startup files or approve update hashes on my behalf.

## First run

- Use a regular user account. Skip this installer if you already have a private version. Never clone into your household data directory.
- If you downloaded a ZIP, type `cd ` including the space, drag the extracted folder into Terminal and press Return. Check `python3 --version`, then run `sh setup.sh`. No administrator access is needed for Chickadee itself.
- If Python is missing, use [Python for macOS](https://www.python.org/downloads/macos/) or your Linux distribution's Python packages. On Debian-based systems the venv component may require the python3-venv package. If pip cannot reach the package index, fix connectivity and retry. Keep TLS checks enabled.
- For a noninteractive first install use `sh setup.sh --timezone Europe/Paris` with your own IANA time zone. To enable an already installed local Ollama with granite4:3b, add `--ollama` on the first install. No model is downloaded. This sends relevant context to your local Ollama service on port 11434. Verify the service and model are local before enabling it.
- Run `~/.local/bin/chickadee doctor` with the assistant closed. A pass covers release integrity, database integrity, time zone loading and offline conversations. It does not test the model.
- Run `~/.local/bin/chickadee`. For the short command in the current shell, run `export PATH="$HOME/.local/bin:$PATH"`. This does not change shell startup files.
- To change settings later, exit and edit only the timezone or ollama fields in `~/.local/share/chickadee/data/config.json` locally. Use JSON true or false for ollama. Run doctor before restarting. Existing dated records retain their saved timestamps.

## Updating

Exit with /exit first. Keep an independent private backup. Run `~/.local/bin/chickadee check` to compare build numbers, then `~/.local/bin/chickadee update`. These commands contact GitHub. The default chat and doctor commands work offline.

For a new build, supply the full SHA-256 of release.txt from an independently trusted release announcement or a separately reviewed checkout. If you cannot verify the digest, cancel. It pins the complete set of runtime files. A checksum copied from the same unreviewed download cannot establish authorship. The first install trusts your reviewed source checkout. Releases are not digitally signed.

The updater rejects changed or older build numbers, verifies downloaded files, runs synthetic tests, backs up settings and SQLite, and rehearses migration on a copy. It checks the migrated database before selecting the new version. After a successful update it starts the assistant unless you use `update --no-start`. An unchanged version exits. The management program, dependencies and any separate device adapters require their own reviewed upgrade if their interfaces change.

## Recovery and removal

- If a session is active, close it normally. Never remove lock files to bypass the check.
- A failed migration triggers restoration. If interrupted, run doctor to finish pending recovery, then run it again to verify. If recovery fails, stop and retain all files. Never replace a database containing later changes with an older backup.
- Previous releases and owner-only backup folders stay under `~/.local/share/chickadee`. They include plaintext personal records. Keep the whole directory private. The first setup creates a settings snapshot before the first database exists.
- To remove the local edition, exit and move its launcher and installation directory to a private location. Keep the data folder and backups until you are certain you no longer need them. Removing the source checkout alone leaves the installed app and data intact.
