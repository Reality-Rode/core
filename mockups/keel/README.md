# Keel

Interactive UI mockup of the RealityRode reliability console. Demo data only. It is not wired to the harness, the knowledge store, or production traces.

## Run

Node 22.

```bash
cd mockups/keel
npm install
npm run dev
```

The dev server prints a local URL. Screens: Overview, Agents, Traces, Knowledge, Evals, Correlation, Settings.

## Notes

- `node_modules` and `package-lock.json` are not in this folder. `npm install` restores dependencies.
- A few binary images under `public/__grok` (the hosted install page) were omitted. They are not part of the console UI.
