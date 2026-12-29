import type { PolicyMetadata, PolicyMetadataUpdate } from "@/lib/api";

export type MetadataDraft = Omit<PolicyMetadata, "tags"> & { tags: string };

export function metadataDraft(metadata?: Partial<PolicyMetadata>): MetadataDraft {
  return {
    title: metadata?.title ?? "",
    description: metadata?.description ?? "",
    tags: metadata?.tags?.join(", ") ?? "",
  };
}

export function metadataFromDraft(draft: MetadataDraft): PolicyMetadata {
  return {
    title: draft.title.trim(),
    description: draft.description.trim(),
    tags: [...new Set(draft.tags.split(",").map(tag => tag.trim().toLowerCase()).filter(Boolean))],
  };
}

export function metadataUpdate(id: string, original: PolicyMetadata, draft: MetadataDraft): PolicyMetadataUpdate | null {
  const previous = metadataDraft(original);
  const next = metadataFromDraft(draft);
  const patch: PolicyMetadataUpdate = { id };
  // Compare the raw inputs first. Editing a title must not normalize legacy tags.
  if (draft.title !== previous.title && next.title !== original.title) patch.title = next.title;
  if (draft.description !== previous.description && next.description !== original.description) patch.description = next.description;
  if (draft.tags !== previous.tags && JSON.stringify(next.tags) !== JSON.stringify(original.tags)) patch.tags = next.tags;
  return Object.keys(patch).length > 1 ? patch : null;
}
