# Maintaining Chickadee

Use only synthetic fixtures. Keep the public standalone assistant, ephemeral demo and any separate device adapters distinct. Never import a working household directory, private adapters, personal notes, raw benchmark reports, identities or secret values. Preserve offline defaults. Keep code separate from state. Do not enable external actions.

For each meaningful change, update the relevant documentation and BENCHMARKS.md with evidence. Separate scripted tests from measured model performance. Describe failures and limits plainly.

Review new paths individually before extending .gitignore. Keep the fixed file list in manage.py. For a runtime change, increment the build and run python3 -I build_release.py NUMBER. Review the manifest. Publish the approved release digest separately after validating the exact release. Changes to the manager or dependency set require separate instructions.

Run python3 -I privacy.py on staged files and inspect the diff for contextual identifiers. From a clean export run python3 -I demo.py and python3 -I test_install.py. Keep CI read-only and free of secrets. Never force-push or overwrite unrelated changes.
