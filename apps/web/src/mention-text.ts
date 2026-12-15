// Mentions in texts and notes (ADR-0046), as plain functions without UI dependencies.

/** `[[<item id>|label]]` or `[[<item id>]]`, as the server reads it (ADR-0046). */
const MENTION = /\[\[([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})(?:\|([^[\]\n]{0,200}))?\]\]/g;

const FALLBACK_LABEL = "Eintrag";

export type MentionPart = string | { id: string; label: string };

/** Text split into plain runs and mentions, for showing mentions as links. */
export function mentionParts(text: string): MentionPart[] {
  const parts: MentionPart[] = [];
  let last = 0;
  for (const match of text.matchAll(MENTION)) {
    if (match.index > last) parts.push(text.slice(last, match.index));
    parts.push({ id: match[1]!.toLowerCase(), label: match[2]?.trim() || FALLBACK_LABEL });
    last = match.index + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

/** The text with each mention replaced by its label, for feed cards and headlines. */
export function plainMentions(text: string): string {
  return mentionParts(text)
    .map((part) => (typeof part === "string" ? part : part.label))
    .join("");
}
