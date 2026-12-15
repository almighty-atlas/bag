import type { RefObject } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

import { api, type ItemSummary, type LinkedItem } from "./api";
import { href } from "./app";
import { feedText } from "./feed-text";
import { kindLabel } from "./labels";
import { mentionParts, plainMentions } from "./mention-text";

export const SUGGESTIONS = 6;

/** A mention of the item, its label being its headline without characters the syntax uses. */
export function mentionToken(item: ItemSummary): string {
  const label = plainMentions(feedText(item).headline)
    .replace(/[[\]|]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 80);
  return label ? `[[${item.id}|${label}]]` : `[[${item.id}]]`;
}

/** A started mention right before the caret: "[[" and what was typed after it on that line. */
export function openMention(value: string, caret: number): { start: number; query: string } | null {
  const before = value.slice(0, caret);
  const start = before.lastIndexOf("[[");
  if (start < 0) return null;
  const query = before.slice(start + 2);
  if (query.length > 60 || /[[\]\n|]/.test(query)) return null;
  return { start, query };
}

/** The value with the started mention replaced by the token, and the caret after it. */
export function insertMention(value: string, start: number, caret: number, token: string) {
  const text = `${value.slice(0, start)}${token}${value.slice(caret)}`;
  return { value: text, caret: start + token.length };
}

/**
 * Suggestions for a text field (ADR-0046): typing "[[" lists recent items, more letters search,
 * and Enter or a tap inserts the chosen item's mention. Arrow keys move, Escape closes. The field
 * keeps the focus; the list is announced as its listbox.
 */
export function MentionSuggest({
  field,
  value,
  onChange,
  exclude,
}: {
  field: RefObject<HTMLTextAreaElement | HTMLInputElement | null>;
  value: string;
  onChange: (value: string) => void;
  exclude?: string;
}) {
  const [open, setOpen] = useState<{ start: number; query: string } | null>(null);
  const [options, setOptions] = useState<ItemSummary[]>([]);
  const [active, setActive] = useState(0);
  const listId = useRef(`mentions-${Math.random().toString(36).slice(2)}`).current;

  // Follow the caret: typing, clicking and arrow keys can all open or close a mention.
  useEffect(() => {
    const element = field.current;
    if (!element) return;
    const update = () => setOpen(openMention(element.value, element.selectionStart ?? element.value.length));
    const close = () => setOpen(null);
    element.addEventListener("input", update);
    element.addEventListener("click", update);
    element.addEventListener("blur", close);
    return () => {
      element.removeEventListener("input", update);
      element.removeEventListener("click", update);
      element.removeEventListener("blur", close);
    };
  }, [field]);

  const query = open?.query.trim() ?? null;
  useEffect(() => {
    if (query === null) {
      setOptions([]);
      return;
    }
    let live = true;
    const timer = setTimeout(() => {
      const limit = String(SUGGESTIONS + 1);
      const lookup =
        query.length >= 2
          ? api.search({ q: query, limit }).then((page) => page.results as ItemSummary[])
          : api.items({ limit }).then((page) => page.items);
      lookup
        .then((items) => {
          if (!live) return;
          setOptions(items.filter((item) => item.id !== exclude).slice(0, SUGGESTIONS));
          setActive(0);
        })
        .catch(() => live && setOptions([]));
    }, 150);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [query, exclude]);

  const pick = (item: ItemSummary) => {
    const element = field.current;
    if (!element || !open) return;
    const caret = element.selectionStart ?? value.length;
    const next = insertMention(value, open.start, caret, mentionToken(item));
    onChange(next.value);
    setOpen(null);
    requestAnimationFrame(() => {
      element.focus();
      element.setSelectionRange(next.caret, next.caret);
    });
  };

  const showing = open !== null && options.length > 0;
  useEffect(() => {
    const element = field.current;
    if (!element) return;
    element.setAttribute("aria-autocomplete", "list");
    element.setAttribute("aria-expanded", String(showing));
    if (showing) {
      element.setAttribute("aria-controls", listId);
      element.setAttribute("aria-activedescendant", `${listId}-${active}`);
    } else {
      element.removeAttribute("aria-controls");
      element.removeAttribute("aria-activedescendant");
    }
    const onKey = (event: Event) => {
      const key = (event as KeyboardEvent).key;
      if (!showing) return;
      if (key === "ArrowDown" || key === "ArrowUp") {
        event.preventDefault();
        const step = key === "ArrowDown" ? 1 : options.length - 1;
        setActive((current) => (current + step) % options.length);
      } else if (key === "Enter" || key === "Tab") {
        event.preventDefault();
        const chosen = options[active];
        if (chosen) pick(chosen);
      } else if (key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setOpen(null);
      }
    };
    element.addEventListener("keydown", onKey);
    return () => element.removeEventListener("keydown", onKey);
  });

  if (!showing) return null;
  return (
    <ul class="mention-list" role="listbox" id={listId} aria-label="Eintrag erwähnen">
      {options.map((item, index) => (
        <li
          key={item.id}
          id={`${listId}-${index}`}
          role="option"
          aria-selected={index === active}
          // Keep the focus in the field: a mousedown would blur it before the click.
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => pick(item)}
        >
          {plainMentions(feedText(item).headline)} <span class="muted">· {kindLabel(item.kind)}</span>
        </li>
      ))}
    </ul>
  );
}

/** A text with its mentions as links to the mentioned items. */
export function MentionText({ text }: { text: string }) {
  return (
    <>
      {mentionParts(text).map((part, index) =>
        typeof part === "string" ? (
          part
        ) : (
          <a key={index} class="mention" href={href({ name: "item", id: part.id })}>
            {part.label}
          </a>
        ),
      )}
    </>
  );
}

/** "Erwähnt in …": items whose text or note mentions this one; nothing while there are none. */
export function MentionedIn({ id }: { id: string }) {
  const [items, setItems] = useState<LinkedItem[]>([]);
  useEffect(() => {
    let live = true;
    api
      .mentionedIn(id)
      .then((page) => live && setItems(Array.isArray(page.items) ? page.items : []))
      .catch(() => live && setItems([]));
    return () => {
      live = false;
    };
  }, [id]);
  if (items.length === 0) return null;
  return (
    <section class="card mentioned-in" aria-labelledby="mentioned-heading">
      <h2 id="mentioned-heading">Erwähnt in</h2>
      <ul>
        {items.map((item) => (
          <li key={item.id}>
            <a href={href({ name: "item", id: item.id })}>{plainMentions(feedText(item).headline)}</a>{" "}
            <span class="muted">· {kindLabel(item.kind)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
