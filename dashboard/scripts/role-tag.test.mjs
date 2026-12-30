import { deepEqual, equal } from "node:assert/strict";
import { test } from "node:test";
import { retargetTaggedStarter, roleMatches, roleTagOptions } from "../src/lib/roleTags.ts";

test("the picker offers distinct remaining labels and no blank or duplicate creation", () => {
  const available = ["Build", " build ", "Review", "Reviews", "  "];
  deepEqual(roleTagOptions(available, ["REVIEW"], "  "), [
    { tag: "Build", create: false }, { tag: "Reviews", create: false },
  ]);
  deepEqual(roleTagOptions(available, ["REVIEW"], " review "), [{ tag: "Reviews", create: false }]);
  deepEqual(roleTagOptions([], ["Straße"], "STRASSE"), []);
  deepEqual(roleTagOptions([], [], " "), []);
  deepEqual(roleTagOptions([], ["Blue"], "  green team  "), [{ tag: "green team", create: true }]);
});

test("exact matches come first and a substring can become a separate label", () => {
  const available = ["Preflight", "Flight", "Planning"];
  deepEqual(roleTagOptions(available, [], "flight"), [
    { tag: "Flight", create: false }, { tag: "Preflight", create: false },
  ]);
  deepEqual(roleTagOptions(available, [], "Plan"), [
    { tag: "Planning", create: false }, { tag: "Plan", create: true },
  ]);
});

test("role search checks name, ID and all current labels, including after clearing", () => {
  const tags = ["one", "two", "three", "four", "North Region"];
  const matches = (query, values) => roleMatches(query, "role-writer", "Editor", values);
  for (const query of ["", " Writ", "EDITOR", "region ", "North Region"]) equal(matches(query, tags), true);
  equal(matches("region", []), false);
  equal(matches("region", ["South"]), false);
  equal(roleMatches("south", "role-writer", undefined, ["South"]), true);
});

test("setting a new role ID after tagging updates only generated starters", () => {
  const previous = "---\nid: role-custom\n---\nBody role-custom";
  const next = previous.replaceAll("role-custom", "role-lead");
  const tags = "studio_tags: [role-custom, $&]\n";
  const tagged = previous.replace("\n---", () => "\n" + tags + "---");
  equal(retargetTaggedStarter(tagged, previous, next), next.replace("\n---", () => "\n" + tags + "---"));
  equal(retargetTaggedStarter(tagged + " edited", previous, next), tagged + " edited");
});
