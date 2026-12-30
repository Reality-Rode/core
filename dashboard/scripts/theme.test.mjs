import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { runInNewContext } from "node:vm";
import { build } from "vite";
import { readTheme, saveTheme } from "../src/lib/theme.ts";

const startupScript = await readFile(new URL("../assets/theme.js", import.meta.url), "utf8");
const htmlTemplate = await readFile(new URL("../index.html", import.meta.url), "utf8");
const initialTheme = htmlTemplate.match(/<html[^>]*\bdata-theme="([^"]+)"/)?.[1];

function bootWith(host) {
  const document = { documentElement: { dataset: { theme: initialTheme } } };
  runInNewContext(startupScript, { document, window: host });
  return document.documentElement.dataset.theme;
}

function storageHost(value = null) {
  const values = new Map([["rr.theme.v1", value]]);
  return {
    localStorage: {
      getItem: key => values.get(key) ?? null,
      setItem: (key, theme) => values.set(key, theme),
    },
  };
}

test("startup and React honor only exact saved theme values", () => {
  assert.equal(initialTheme, "dark");
  for (const value of [null, "dark", "light", "Light", " light ", "invalid"]) {
    const host = storageHost(value);
    const expected = value === "light" ? "light" : "dark";
    assert.equal(bootWith(host), expected);
    assert.equal(readTheme(host), expected);
  }
});

test("a saved switch survives a new page and accepts switching back", () => {
  const host = storageHost();
  saveTheme("light", host);
  assert.equal(host.localStorage.getItem("rr.theme.v1"), "light");
  assert.equal(bootWith(host), "light");
  assert.equal(readTheme(host), "light");
  saveTheme("dark", host);
  assert.equal(host.localStorage.getItem("rr.theme.v1"), "dark");
  assert.equal(bootWith(host), "dark");
  assert.equal(readTheme(host), "dark");
});

test("startup falls back and saving returns safely if storage is denied", () => {
  const deny = () => { throw new Error("Storage blocked"); };
  for (const host of [
    { get localStorage() { return deny(); } },
    { localStorage: { getItem: deny, setItem: deny } },
  ]) {
    assert.equal(bootWith(host), "dark");
    assert.equal(readTheme(host), "dark");
    assert.doesNotThrow(() => saveTheme("light", host));
  }
});

test("the built viewer has a same-origin blocking script before styles and modules", async () => {
  const { output } = await build({
    root: fileURLToPath(new URL("../", import.meta.url)),
    envFile: false,
    publicDir: false,
    logLevel: "error",
    build: { write: false },
  });
  const html = String(output.find(file => file.fileName === "index.html").source);
  const startupTag = '<script src="/assets/theme.js"></script>';
  const startup = html.indexOf(startupTag);
  assert.ok(startup >= 0);
  for (const marker of ["<style", 'type="module"', 'rel="stylesheet"']) {
    assert.ok(html.indexOf(marker) > startup, marker);
  }
  const emitted = output.find(file => file.fileName === "assets/theme.js");
  assert.equal(String(emitted?.source), startupScript);
});
