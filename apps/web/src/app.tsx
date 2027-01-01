import { useEffect, useState } from "preact/hooks";

import { ApiError, api, type Session } from "./api";
import { Feed } from "./feed";
import { Icon } from "./icons";
import { ItemView } from "./item";
import { TimelinePage } from "./timeline";
import { Login } from "./login";
import { Nav } from "./nav";
import { Organize } from "./organize";
import { apiSenders, startSender } from "./outbox";
import { Pins } from "./pins";
import { SHARE_FIELDS, shareDraft, sharePayload, type SharePayload } from "./share";
import { batchDraft, loadBatch, type ShareBatch } from "./share-store";
import { Tokens } from "./tokens";

export interface Filters {
  kind: string;
  tag: string;
  collection: string;
  from: string; // YYYY-MM-DD or empty
  to: string;
}

export const EMPTY_FILTERS: Filters = { kind: "", tag: "", collection: "", from: "", to: "" };

/** Hash routes keep the static build free of server-side rewrites. */
export type Route =
  | { name: "feed"; query: string; trashed: boolean; filters: Filters }
  // `page` opens the text of that PDF page (ADR-0039), `query` marks its words there.
  | { name: "item"; id: string; page?: number; query?: string }
  | { name: "organize" }
  | { name: "pins" }
  | { name: "tokens" }
  | { name: "timeline"; year: number | null }
  // A stored pending share (batch), or the legacy GET form that carries its fields in the URL.
  | { name: "share"; batch: string | null; payload: SharePayload };

export type FeedRoute = Extract<Route, { name: "feed" }>;

export const FEED: FeedRoute = { name: "feed", query: "", trashed: false, filters: EMPTY_FILTERS };

const DATE = /^\d{4}-\d{2}-\d{2}$/;
const BATCH_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export function parseRoute(hash: string): Route {
  const [path = "", search = ""] = hash.replace(/^#/, "").split("?");
  const params = new URLSearchParams(search);
  const itemMatch = /^\/items\/([0-9a-f-]{36})$/.exec(path);
  if (itemMatch?.[1] !== undefined) {
    const page = Number(params.get("seite"));
    if (!Number.isInteger(page) || page < 1 || page > 100_000) return { name: "item", id: itemMatch[1] };
    return { name: "item", id: itemMatch[1], page, query: params.get("q") ?? "" };
  }
  if (path === "/tokens") return { name: "tokens" };
  if (path === "/zeitstrahl") {
    const year = Number(params.get("jahr"));
    return { name: "timeline", year: Number.isInteger(year) && year >= 1900 && year <= 9998 ? year : null };
  }
  if (path === "/organize") return { name: "organize" };
  if (path === "/merkliste") return { name: "pins" };
  if (path === "/share") {
    const batch = params.get("batch") ?? "";
    return { name: "share", batch: BATCH_ID.test(batch) ? batch : null, payload: sharePayload(params) };
  }
  const date = (key: string) => {
    const value = params.get(key) ?? "";
    return DATE.test(value) ? value : "";
  };
  return {
    name: "feed",
    query: params.get("q") ?? "",
    trashed: params.get("trashed") === "1",
    filters: {
      kind: params.get("kind") ?? "",
      tag: params.get("tag") ?? "",
      collection: params.get("collection") ?? "",
      from: date("from"),
      to: date("to"),
    },
  };
}

/** Hash route for a GET share (/share?title=&text=&url=), so it follows the POST path; else null. */
export function sharedRoute(pathname: string, search: string): string | null {
  if (pathname !== "/share") return null;
  return href({ name: "share", batch: null, payload: sharePayload(new URLSearchParams(search)) });
}

export function href(route: Route): string {
  if (route.name === "item") {
    if (!route.page) return `#/items/${route.id}`;
    const params = new URLSearchParams({ seite: String(route.page) });
    if (route.query) params.set("q", route.query);
    return `#/items/${route.id}?${params}`;
  }
  if (route.name === "tokens") return "#/tokens";
  if (route.name === "timeline") return route.year ? `#/zeitstrahl?jahr=${route.year}` : "#/zeitstrahl";
  if (route.name === "organize") return "#/organize";
  if (route.name === "pins") return "#/merkliste";
  if (route.name === "share") {
    const params = new URLSearchParams();
    if (route.batch) params.set("batch", route.batch);
    else {
      for (const name of SHARE_FIELDS) {
        for (const value of route.payload[name]) params.append(name, value);
      }
    }
    return `#/share?${params}`;
  }
  const params = new URLSearchParams();
  if (route.query) params.set("q", route.query);
  if (route.trashed) params.set("trashed", "1");
  for (const [key, value] of Object.entries(route.filters)) {
    if (value) params.set(key, value);
  }
  const query = params.toString();
  return query ? `#/?${query}` : "#/";
}

export function App() {
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [route, setRoute] = useState<Route>(() => {
    const shared = sharedRoute(location.pathname, location.search);
    if (shared !== null) history.replaceState(null, "", `/${shared}`);
    return parseRoute(location.hash);
  });

  useEffect(() => {
    const onHash = () => setRoute(parseRoute(location.hash));
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    api
      .session()
      .then(setSession)
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 401) setSession(null);
        else setSession(null);
      });
  }, []);

  // Captures waiting in the outbox go out once signed in, when back online and every 30 s.
  const signedIn = Boolean(session);
  useEffect(() => (signedIn ? startSender(apiSenders) : undefined), [signedIn]);

  if (session === undefined) return <main class="centered">Lade…</main>;
  if (session === null) return <Login onLogin={setSession} />;

  const signOut = () =>
    api.logout().finally(() => {
      setSession(null);
    });

  return (
    <>
      <header class="topbar">
        <a href="#/" class="brand">
          <Icon name="bag" /> Bag of Holding
        </a>
        <Nav route={route} user={session.username ?? session.display_name} onSignOut={signOut} />
      </header>
      <main>
        {route.name === "item" && <ItemView key={route.id} id={route.id} page={route.page ?? null} query={route.query ?? ""} />}
        {route.name === "tokens" && <Tokens />}
        {route.name === "organize" && <Organize />}
        {route.name === "pins" && <Pins />}
        {route.name === "timeline" && <TimelinePage year={route.year} />}
        {route.name === "feed" && <Feed route={route} share={null} />}
        {route.name === "share" && <SharePage batch={route.batch} payload={route.payload} />}
      </main>
    </>
  );
}

/** Opens the capture form on a pending share; an unknown or already finished batch says so. */
function SharePage({ batch, payload }: { batch: string | null; payload: SharePayload }) {
  const [loaded, setLoaded] = useState<ShareBatch | null | undefined>(batch ? undefined : null);
  useEffect(() => {
    if (!batch) return;
    setLoaded(undefined);
    loadBatch(batch)
      .then(setLoaded)
      .catch(() => setLoaded(null));
  }, [batch]);
  if (loaded === undefined) return <p>Lade…</p>;
  if (batch === null) return <Feed route={FEED} share={{ batch: null, draft: shareDraft(payload) }} />;
  if (loaded === null) {
    return (
      <>
        <p class="hint">Dieser geteilte Inhalt ist nicht mehr offen: gespeichert oder verworfen.</p>
        <Feed route={FEED} share={null} />
      </>
    );
  }
  return <Feed key={loaded.id} route={FEED} share={{ batch: loaded, draft: batchDraft(loaded) }} />;
}
