import { describe, expect, it } from "vitest";

import { platformTheme } from "./theme";

describe("platformTheme", () => {
  it("follows the platform", () => {
    expect(platformTheme("Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)", 5)).toBe("ios");
    expect(platformTheme("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", 5)).toBe("ios");
    expect(platformTheme("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", 0)).toBe("catppuccin");
    expect(platformTheme("Mozilla/5.0 (Linux; Android 16)", 5)).toBe("android");
    expect(platformTheme("Mozilla/5.0 (X11; Linux x86_64)", 0)).toBe("catppuccin");
  });
});
