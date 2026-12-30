## Summary

Studio explains a badly formatted draft correctly.

## Changes

- When a model returns a draft with invalid frontmatter, Studio now says that the response failed validation. Before, it said to check the connection.
- The drafting instructions ask for quotes around frontmatter text that needs them, so this should happen less often.

## Verification

- A new test sends a draft with invalid frontmatter. It fails without the fix.
- One of two small drafts with a real Claude account failed with the connection message. Its reply was not kept, so this cause is likely but not confirmed for that run.
