## Summary

A role, policy or workflow keeps all its fields when one of them contains `---`. Before, RealityRode stopped reading at the first `---`, so a description such as `Checks --- then reports` removed the forbidden actions that came after it.

## Changes

- `injector.py` has one function, `split_frontmatter`, that ends the fields at a line of their own. Role packs, session admission, generated Claude agents and accepted notes now use it instead of four separate splits.
- A file with a loosely written closing line, such as `----`, is read as before, also when its body has a `---` rule.
- A role whose fields are all indented, or whose YAML is not valid, keeps a plain list of forbidden actions with one item a line. Before, that list was lost.
- New tests cover `---` in a description, a comment, a quoted value and a multi-line value, with both line endings.

## Why

`forbidden` decides if a role may edit. Studio, the proposal checks and the knowledge store already read these files correctly, so a role could pass every check and still run without its limits.

## Subsystem Impact

Reading of roles, policies and workflows. Files without `---` inside their fields read the same.

Organization packs, role tags and provider preferences still refuse `---`, because an older installation can read the same file.
