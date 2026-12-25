# Chickadee

How much of a household assistant can I run on an 8 GB M1 MacBook Air that I still use every day?

I started with calendars, reminders and home maintenance. One tricky part turned out to be figuring out when a follow-up actually changes something. “How about Saturday morning?” should show availability. “The second one, but make it 45 minutes” should remember which appointment we were talking about and show the proposed change.

This is a runnable snapshot of the 1.7 RC1 conversation experiment. It uses a temporary SQLite database, a simulated chat queue, calendar and reminders. The clock starts on Thursday, December 3, 2026 at 8 AM Eastern.

## Run it

Use Python 3.12 on macOS or Linux. From this directory run

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python demo.py
python demo.py --try
```

Try these messages in order.

> Schedule lunch Friday at noon.<br>
> How about Saturday morning?<br>
> The second one, but make it 45 minutes.

You should see a preview for Saturday from 9 to 9:45 AM. Reply with the confirmation shown or try changing the time again. Type /exit to discard the session.

## What the tests measure

Eight development scenarios check scheduling, interruptions, stale confirmations and maintenance. The test runner fails if any of these use the shared inference interface. Three more test how a model decision passes through the system. Offline, those three answers are scripted. Interactive offline mode has no model.

With granite4:3b already installed and Ollama running locally, use `python demo.py --live` for real inference or add `--try` for interactive use. Only the local Ollama endpoint is allowed by the simulation. Use fictional data in either mode. The harness is a test fixture, not a security boundary.

## Inside the experiment

- src/compare17.py contains the conversations and checks simulated writes.
- src/conversation17.py tracks a draft for each conversation and offers bounded read-only choices to the model. Older routing still handles unmatched input.
- src/chickadee_benchmark164.py contains the synthetic fixtures.
- This public variant removes live delivery, account access and background workers. Use demo.py as the entry point. The private installation, native Apple bridge, credentials, household records and deployment instructions are excluded.

One draft at a time is a real constraint. A useful next test is whether Chickadee can answer a maintenance question mid-scheduling and resume the right appointment without an unintended edit. Contributions of fictional conversations with expected outcomes would help. Please leave personal messages, logs and configuration out of issues.

## Development

Read [the experiment notes](BENCHMARKS.md) and [privacy instructions](SECURITY.md) before contributing. This repository contains a standalone simulation. Personal configuration and live integrations belong outside this checkout.

Released under the [MIT License](LICENSE).
