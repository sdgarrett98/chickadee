# Conversation experiments

## 1.7 RC1 public simulation

Can the assistant carry a correction across several turns without asking a model to interpret each message?

The offline run on Linux with Python 3.12 passed eight core scripts with zero calls to the shared inference interface. These cover unrelated follow-ups, time exclusions, day changes, revised confirmations, interruptions, filter maintenance, gutters and cancellation. Three additional tests passed with scripted navigation answers. These are development cases. They cannot establish accuracy on unseen messages or performance on an 8 GB Mac.

Run `python demo.py` to reproduce. The test fails on a missed assertion or an inference attempt in a core script.

## Earlier local model experiment

On an 8 GB M1 Air, an earlier 60-example test compared a text check with model-extracted quotes followed by validation. Both detected 29 of 30 intended changes and suggested two unwanted changes among 30 controls. Quote extraction alone detected all 30 but suggested 24 unwanted changes. These were proposed edits only. The added model call did not improve the checked result on this set.

## Next test

Use fresh fictional conversations that switch between a maintenance question and an unfinished appointment. Track incorrect actions separately from missed requests, along with inference calls, warm latency and memory pressure. Test on the target machine before making any speed claims.

## Local installation, build 1

The Linux test installs into an empty temporary home and starts separate processes to save and retrieve a fictional event, task and filter size. It checks an active-session lock, an unapproved release, corrupt content, path substitution and downgrade rejection. A forced migration failure deletes the test items before throwing an exception. The test requires them to be readable again with the old release active before it accepts the next build.

Run `python3 -I test_install.py` with the dependencies installed. The update test supplies local fixture bytes, so it does not measure download reliability. The eight core conversations and three scripted navigation checks remain separate from real inference.

## Build 2 · appliance documents

The offline installation suite exercises opt-in, refusal, restart expiry, path rejection, text pagination, error codes, empty replacement, property isolation, explicit recurring care, duplicate detection and removal. The initial router intercepted payment questions and fact declarations. Narrowing the question grammar restored the existing workflows. No model performance is inferred from these synthetic checks. PDF extraction depends on an optional external executable. Retrieval scans the selected appliance's text, so large collections and scans need separate evaluation.
