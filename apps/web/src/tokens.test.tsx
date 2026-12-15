// @vitest-environment happy-dom
/// <reference types="node" />
import { act } from "preact/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ApiToken } from "./api";
import { mount, settle, stubFetch, unmountAll } from "./test-ui";
import { ACCESS, Tokens, expiryFromDate, scopeText } from "./tokens";

afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

const row = (fields: Partial<ApiToken>): ApiToken => ({
  id: "01a0de51-0fcc-7089-ae37-1a0e48153325",
  name: "iPhone",
  created_at: "2026-12-01T10:00:00Z",
  last_used_at: null,
  revoked_at: null,
  scopes: ["capture"],
  expires_at: null,
  ...fields,
});

describe("token page", () => {
  it("creates a capture-only token by default and shows its secret once", async () => {
    const bodies: unknown[] = [];
    stubFetch((url, init) => {
      if (url.pathname !== "/api/v1/tokens") return undefined;
      if (init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as { name: string; scopes: string[] };
        bodies.push(body);
        return { ...row({ name: body.name, scopes: body.scopes as ApiToken["scopes"] }), token: "bag_secret" };
      }
      return [row({})];
    });
    const page = await mount(<Tokens />);
    expect(page.textContent).toContain("einstecken");
    expect(page.textContent).toContain("unbefristet");

    const name = page.querySelector<HTMLInputElement>('input[aria-label="Name des Tokens"]')!;
    await act(() => {
      name.value = "Kurzbefehl";
      name.dispatchEvent(new Event("input"));
    });
    await act(() => {
      page.querySelector("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    });
    await settle();

    expect(bodies).toEqual([{ name: "Kurzbefehl", scopes: ["capture"] }]);
    expect(page.querySelector("code.secret")?.textContent).toBe("bag_secret");
  });

  it("sends the chosen preset and an expiry at the end of the chosen day", async () => {
    const bodies: { scopes: string[]; expires_at?: string }[] = [];
    stubFetch((url, init) => {
      if (init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as { scopes: string[]; expires_at?: string };
        bodies.push(body);
        return { ...row({ scopes: ["capture", "read", "write"] }), token: "bag_x" };
      }
      return url.pathname === "/api/v1/tokens" ? [] : undefined;
    });
    const page = await mount(<Tokens />);
    const full = page.querySelector<HTMLInputElement>('input[value="all"]')!;
    await act(() => full.click());
    const name = page.querySelector<HTMLInputElement>('input[aria-label="Name des Tokens"]')!;
    const date = page.querySelector<HTMLInputElement>('input[type="date"]')!;
    await act(() => {
      name.value = "Laptop";
      name.dispatchEvent(new Event("input"));
      date.value = "2099-01-31";
      date.dispatchEvent(new Event("input"));
    });
    await act(() => {
      page.querySelector("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    });
    await settle();

    expect(bodies[0]?.scopes).toEqual(["capture", "read", "write"]);
    expect(bodies[0]?.expires_at).toBe(new Date(2099, 0, 31, 23, 59, 59).toISOString());
  });

  it("marks expired tokens", async () => {
    stubFetch((url) =>
      url.pathname === "/api/v1/tokens" ? [row({ expires_at: "2020-01-01T00:00:00Z", scopes: ["capture", "read"] })] : undefined,
    );
    const page = await mount(<Tokens />);
    expect(page.textContent).toContain("abgelaufen");
    expect(page.textContent).toContain("einstecken + lesen");
    expect(page.querySelector("tr")?.className).toBe("muted");
  });
});

describe("token helpers", () => {
  it("describes scopes in words", () => {
    expect(scopeText(["capture"])).toBe("einstecken");
    expect(scopeText(["capture", "read", "write"])).toBe("voller Zugriff");
    expect(scopeText(["read"])).toBe("lesen");
  });

  it("offers a read-only preset for AI assistants (bagc mcp)", () => {
    const preset = ACCESS.find((entry) => entry.id === "readonly")!;
    expect(preset.scopes).toEqual(["read"]);
    expect(preset.hint).toContain("bagc mcp");
  });

  it("treats an empty date as no expiry", () => {
    expect(expiryFromDate("")).toBeNull();
    expect(expiryFromDate("kaputt")).toBeNull();
  });
});
