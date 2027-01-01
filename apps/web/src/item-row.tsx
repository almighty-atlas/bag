import { ItemMenu } from "./actions";
import { Icon, type IconName } from "./icons";
import type { MatchedField } from "./api";
import { href, type FeedRoute } from "./app";
import { feedText, linkSite, type FeedItem } from "./feed-text";
import { itemStatusLabel, kindLabel, linkStatusLabel } from "./labels";
import { matchReasons } from "./match-reasons";
import { plainMentions } from "./mention-text";
import { reminderLabel } from "./reminder";
import { Thumbnail, previewState, thumbnailAlt } from "./thumbnail";

export type Row = FeedItem & {
  matched_fields?: MatchedField[];
  rank?: number;
  /** For a PDF found in its text: the first page with a query word (ADR-0039). */
  page?: number | null;
  pinned_at: string | null;
};

export const KIND_ICON: Record<string, IconName> = {
  text: "text",
  url: "link",
  image: "image",
  document: "document",
  file: "file",
};

/**
 * One entry of the feed, search results or Merkliste: a link to the item, and beside it the
 * "⋯" actions (or, in the trash, the restore button). Tag links filter `route`.
 */
export function ItemRow({
  row,
  route,
  trashed,
  onRestore,
  onPinned,
}: {
  row: Row;
  route: FeedRoute;
  trashed: boolean;
  onRestore?: () => void;
  onPinned?: (pinnedAt: string | null) => void;
}) {
  const text = feedText(row);
  const excerpt = row.excerpt ? plainMentions(row.excerpt) : row.excerpt;
  const reasons = matchReasons(row.matched_fields, row.rank, row.kind);
  const site = linkSite(row);
  const linkState = linkStatusLabel(row.link_status);
  const preview = previewState(row, {
    trashed: trashed || row.deleted_at !== null,
  });
  const withThumb = preview !== "none" && preview !== "trashed";
  return (
    <li class={trashed ? "item-row" : "item-row with-menu"}>
      {trashed && onRestore && (
        <button type="button" class="restore" onClick={onRestore}>
          Wiederherstellen
        </button>
      )}
      <a
        // A trashed row is not a link: no href at all (not an undefined one).
        {...(trashed
          ? {}
          : {
              href: href(
                row.page
                  ? {
                      name: "item",
                      id: row.id,
                      page: row.page,
                      query: route.query,
                    }
                  : { name: "item", id: row.id },
              ),
            })}
        class={withThumb ? "item with-thumb" : "item"}
      >
        {withThumb ? (
          <Thumbnail
            key={row.id}
            id={row.id}
            alt={thumbnailAlt(row)}
            state={preview}
            variant="card"
          />
        ) : (
          <span class="icon" aria-hidden="true">
            <Icon name={row.mime_type === "message/rfc822" ? "mail" : (KIND_ICON[row.kind] ?? "file")} />
          </span>
        )}
        <span class="body">
          <span class={text.headline === excerpt ? "title clamp" : "title"}>
            {text.headline}
          </span>
          {text.details.map((line) => (
            <span
              class={line === excerpt ? "snippet clamp" : "snippet"}
              key={line}
            >
              {line}
            </span>
          ))}
          {reasons && (
            <span class="reasons">
              {reasons}
              {row.page ? <> · Seite {row.page}</> : null}
            </span>
          )}
          <span class="meta">
            {row.pinned_at && (
              <span class="pinned">
                <Icon name="starFilled" /> gemerkt ·{" "}
              </span>
            )}
            {row.remind_at && (
              <span class="reminded">
                <Icon name="alarm" /> {reminderLabel(row.remind_at)}{" "}
                ·{" "}
              </span>
            )}
            {new Date(row.captured_at).toLocaleString()} · {kindLabel(row.kind)}
            {site && <> · {site}</>}
            {linkState && (
              <>
                {" "}
                · <span class="link-state">{linkState}</span>
              </>
            )}
            {row.processing_status !== "ready" && (
              <> · {itemStatusLabel(row.processing_status)}</>
            )}
            {row.tags.map((tag) => (
              <a
                class="tag"
                key={tag}
                href={href({ ...route, filters: { ...route.filters, tag } })}
                onClick={(e) => e.stopPropagation()}
              >
                {tag}
              </a>
            ))}
          </span>
        </span>
      </a>
      {!trashed && (
        <ItemMenu
          item={row}
          label={text.headline}
          {...(onPinned ? { onPinned } : {})}
        />
      )}
    </li>
  );
}
