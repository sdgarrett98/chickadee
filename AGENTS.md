# Maintaining Chickadee

Keep the public demo separate from the private assistant. Use only synthetic fixtures. Never import a working household directory, personal notes, raw benchmark reports or machine identifiers. Preserve local-only inference and the disabled external integrations.

For each meaningful change, update the relevant documentation and BENCHMARKS.md with new evidence. Separate scripted navigation tests from measured model performance. Keep the voice practical and specific. Describe failures and known limits.

Review new paths individually before extending .gitignore. Run python3 -I privacy.py on the staged tree, inspect the diff for contextual identifiers, and run python3 -I demo.py from a clean export before publishing. Keep CI read-only and free of secrets. Never force-push or overwrite unrelated changes.
