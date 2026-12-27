# Document provider-aware worktree setup

## Summary

Document how to select the intended worktree when a shared Python environment points at an older checkout.

## Changes

- [`README.md:L94-L117`](https://github.com/Reality-Rode/core/blob/docs/provider-worktree-setup/README.md#L94-L117) — Show how to set the worktree source path, admit with a provider, and retain dashboard history when exporting.

## Why

Editable installations may import pipeline code from a different checkout, causing supported command-line options to be rejected and the wrong provider model hint to be selected.

## Subsystem Impact

Session admission and dashboard export documentation; no runtime code changes.

## Verification

- Set `PYTHONPATH` to this worktree's package source directories, then ran `python -B -m pytest --import-mode=importlib -q -p no:cacheprovider`: 436 passed.
- Ran the documented PowerShell source-path setup with isolated `--data-dir`, followed by `python -B -m pipeline.session_hook ... admit --provider openai` and `record`: admission returned the OpenAI provider and model hint, and recording was compliant.
