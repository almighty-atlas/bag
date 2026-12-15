import type { FieldSource, LinkPreview } from "./api";

const ORIGIN: Record<string, string> = {
  "og:title": "Open Graph",
  "og:description": "Open Graph",
  "twitter:title": "Twitter-Karte",
  "twitter:description": "Twitter-Karte",
  "json-ld": "strukturierte Daten",
  "html:title": "Seitentitel",
  "meta:description": "Meta-Beschreibung",
};

/** Says where the title came from (ADR-0031), so a filled-in title is never a mystery. */
export function titleSource(source: FieldSource | undefined): string | null {
  if (!source) return null;
  if (source.source === "user") {
    return source.cleared
      ? "Von dir geleert. Er wird nicht automatisch neu gesetzt."
      : "Von dir gesetzt. Er wird nicht automatisch überschrieben.";
  }
  if (source.source === "url_fetch") {
    const origin = source.origin ? ORIGIN[source.origin] : undefined;
    return origin ? `Aus der gespeicherten Seite (${origin}).` : "Aus der gespeicherten Seite.";
  }
  return null;
}

function date(value: string | null): string | null {
  if (!value) return null;
  const parsed = new Date(value);
  // Only a full date is shown as one; anything else stays as the page wrote it.
  return /^\d{4}-\d{2}-\d{2}/.test(value) && !Number.isNaN(parsed.getTime()) ? parsed.toLocaleDateString() : value;
}

/** Whether `url` is an absolute http(s) address, the only kind a link may point to. */
function safeUrl(url: string | null): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
}

/**
 * The saved page's own hints as plain text: site, description, author, date and its canonical
 * address. Nothing loads from the page's server; missing fields are simply left out.
 */
export function LinkCard({ link, saved }: { link: LinkPreview; saved: string | null }) {
  const canonical = safeUrl(link.canonical_url);
  const facts = [link.author, date(link.published)].filter(Boolean).join(" · ");
  const fields = [link.site_name, link.description, facts, canonical];
  if (!fields.some(Boolean)) return null;
  return (
    <section class="card link-card" aria-labelledby="link-card-heading">
      <h2 id="link-card-heading">Seite</h2>
      {link.site_name && <p class="site">{link.site_name}</p>}
      {link.description && <p class="description">{link.description}</p>}
      {facts && <p class="meta">{facts}</p>}
      {canonical && canonical !== saved && (
        <p class="meta">
          Eigentliche Adresse:{" "}
          <a href={canonical} target="_blank" rel="noopener noreferrer">
            {canonical}
          </a>
        </p>
      )}
      {link.fetched_at && <p class="hint">Aus der Seite gelesen am {new Date(link.fetched_at).toLocaleString()}.</p>}
    </section>
  );
}
