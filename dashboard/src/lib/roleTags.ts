// Match the author's tag validation, including case expansions such as ß to SS.
const key = (value: string) => value.trim().toLowerCase().toUpperCase().toLowerCase();

export function roleTagOptions(available: string[], selected: string[], query: string) {
  const seen = new Set(selected.map(key));
  const term = key(query);
  const options: { tag: string; create: boolean }[] = [];
  if (term && seen.has(term)) return options;
  for (const tag of available) {
    const id = key(tag);
    if (!id || seen.has(id) || !id.includes(term)) continue;
    seen.add(id);
    options.push({ tag: tag.trim(), create: false });
  }
  options.sort((a, b) => Number(key(b.tag) === term) - Number(key(a.tag) === term)
    || a.tag.localeCompare(b.tag));
  if (term && !seen.has(term)) options.push({ tag: query.trim(), create: true });
  return options;
}

export function roleMatches(query: string, id: string, name: string | undefined, tags: string[]) {
  const term = key(query);
  return [id, name ?? "", ...tags].some(value => key(value).includes(term));
}

// Only regenerate an untouched Studio starter with the one line appended
// by the tag editor. Never substitute identifiers in user-authored YAML.
export function retargetTaggedStarter(markdown: string, previous: string, next: string) {
  const line = markdown.match(/^studio_tags: \[.*\]\n/m)?.[0];
  if (!line || markdown.replace(line, "") !== previous) return markdown;
  return next.replace("\n---\n", () => "\n" + line + "---\n");
}
