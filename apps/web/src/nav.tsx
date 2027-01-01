import { useEffect, useRef, useState } from "preact/hooks";

import { FEED, href, type Route } from "./app";
import { Icon, type IconName } from "./icons";
import { ThemeSwitch } from "./theme";

/** Which entry marks the current page (`aria-current`); null when the page has no entry of its own. */
export function currentEntry(route: Route): "feed" | "pins" | "timeline" | "organize" | "trash" | "tokens" | null {
  if (route.name === "organize" || route.name === "tokens" || route.name === "pins" || route.name === "timeline")
    return route.name;
  if (route.name === "feed") return route.trashed ? "trash" : "feed";
  return null;
}

/**
 * Material navigation: a rail from 900 px; below that a bar with the three main pages and "Mehr",
 * which discloses the rest. All links stay in the DOM (hidden by CSS only), so touch, keyboard
 * and screen readers get the same set, including token management and sign-out.
 */
export function Nav({ route, user, onSignOut }: { route: Route; user: string; onSignOut: () => void }) {
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const root = useRef<HTMLElement>(null);
  const current = currentEntry(route);

  useEffect(() => setOpen(false), [route]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      toggle.current?.focus();
    };
    const onPointer = (event: Event) => {
      if (root.current && !root.current.contains(event.target as Node)) setOpen(false);
    };
    addEventListener("keydown", onKey);
    addEventListener("pointerdown", onPointer);
    return () => {
      removeEventListener("keydown", onKey);
      removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  const link = (entry: NonNullable<typeof current>, target: string, label: string, icon: IconName, more = false) => (
    <a href={target} class={more ? "more" : "main"} aria-current={current === entry ? "page" : undefined}>
      <Icon name={icon} />
      <span class="nav-label">{label}</span>
    </a>
  );

  return (
    <nav ref={root} aria-label="Hauptmenü">
      <div id="nav-links" class={open ? "nav-links open" : "nav-links"}>
        {link("feed", href(FEED), "Feed", "home")}
        {link("pins", href({ name: "pins" }), "Merkliste", "star")}
        {link("timeline", href({ name: "timeline", year: null }), "Zeitstrahl", "calendar")}
        {link("organize", href({ name: "organize" }), "Tags & Sammlungen", "label", true)}
        {link("trash", href({ ...FEED, trashed: true }), "Papierkorb", "trash", true)}
        {link("tokens", href({ name: "tokens" }), "Token", "key", true)}
        <ThemeSwitch className="more theme-switch" />
        <button type="button" class="more signout" onClick={onSignOut} title={`Abmelden (${user})`}>
          <Icon name="logout" />
          <span class="nav-label">
            Abmelden<span class="nav-user"> (<span class="user">{user}</span>)</span>
          </span>
        </button>
      </div>
      <button
        ref={toggle}
        type="button"
        class="menu-toggle"
        aria-expanded={open}
        aria-controls="nav-links"
        onClick={() => setOpen(!open)}
      >
        <Icon name={open ? "close" : "more"} />
        <span class="nav-label">Mehr</span>
      </button>
    </nav>
  );
}
