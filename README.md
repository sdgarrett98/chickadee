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
