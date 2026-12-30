# Chickadee

A household assistant for a single user on macOS or Linux. I’m exploring how much calendar planning, task tracking and household memory I can run on an 8 GB laptop. The default setup works without a model, account or API key.

## Get started

Use Python 3.10 or newer with venv and pip. Download and unzip the [source](https://github.com/sdgarrett98/chickadee/archive/refs/heads/main.zip), then open Terminal in the unzipped folder. Or use Git.

```sh
git clone https://github.com/sdgarrett98/chickadee.git
cd chickadee
```

Review the source before installing. From that folder run

```sh
sh setup.sh
```

Enter your time zone when prompted, for example `Europe/Paris`. The default is UTC. Setup installs dependencies in a separate environment and runs the offline tests. Start the assistant with

```sh
~/.local/bin/chickadee
```

Try one message at a time.

> Schedule lunch tomorrow at noon.<br>
> Show my calendar.<br>
> Remind me to clean the filter tomorrow.<br>
> Remember the filter size at the main residence is 20x25x1.<br>
> Show saved facts.

Type `/exit`, reopen Chickadee and ask again. The entries persist in a local SQLite database. Explicit requests may change local records immediately. **No phone alarms, calendar sync, mail, messaging, purchases or external actions are available in this edition.** Use a separate reminder system for anything time-critical.

Prefer guided setup? [Copy this prompt for ChatGPT or Claude](SETUP.md#guided-setup). [Setup and updates](SETUP.md) also covers optional local inference, recovery and diagnostics.

## Try it without saving records

With the dependencies installed, run the temporary simulation from this folder.

```sh
~/.local/share/chickadee/env/bin/python -I demo.py --try
```

The simulated clock starts on Thursday, December 3, 2026. Try “Schedule lunch Friday at noon”, “How about Saturday morning?” and “The second one, but make it 45 minutes.” Expect a preview for Saturday from 9 to 9:45 AM. Type `/exit` to discard the session.

## Development

Read [the experiment notes](BENCHMARKS.md), [privacy instructions](SECURITY.md) and [maintenance guide](AGENTS.md). Tests use fictional records. Please keep real conversations, settings, database files and screenshots with identifying details out of issues and pull requests.

[MIT License](LICENSE)

## Appliance manuals (build 2)

Ask “How do I clean my dishwasher filter?” For an unknown appliance, check the property and reply yes or no on the next turn within five minutes. Use “appliance bread maker” for an unrecognized type. “Show appliances” lists IDs. Use “How do I clean appliance #2?” when several match.

1. Enter `/model #1 Example DW1` using the actual ID and model. Check the model against the manufacturer document yourself.
2. Put trusted searchable PDF, UTF-8 TXT or Markdown files in `~/.local/share/chickadee/data/manuals/` outside Git. PDF extraction requires Poppler's pdftotext on PATH. Export scans with local OCR first.
3. Enter `/manual #1 guide.pdf`. Repeat for supporting documents. The same filename replaces its extracted text for this appliance. Add household observations with `/note #1 Filter replaced last week`.
4. Ask a specific question or use “show appliance care” or “weekly briefing”. Search returns up to three lexical matches. Page numbers count PDF pages from one. Text uses form feeds for page boundaries. Review the whole source for warnings, conditions and exceptions. The first eight possible interval passages are suggestions and can be incomplete or wrong.
5. After checking the instructions and service history, enter e.g. `/track-care #1 Clean filter every 3 months starting 2030-01-01` using your own first due date. This creates a recurring maintenance record through the existing reminder adapter. Check “show maintenance” for duplicates before adding one. Removing a manual does not cancel an existing schedule.

Use `/remove-manual #1 guide.pdf` to remove indexed text. The same command accepts Model or a household note's displayed name. Original files, messages and backups remain separate. Only place files suitable for every authorized household member in the manuals folder. Extracted text is plaintext in the local database. Questions and replies travel over the chat channel you choose. No online manual lookup, automatic model verification or unattended scheduling.
