import { afterEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { composeDocumentTitle } from "../src/client/ui/document-title.ts";

const moon = "https://moon.saandsa.art";

function mockPage({ framed = false, blocked = false } = {}) {
  const values = new Map<string, string>();
  const dataset = { theme: "dark" };
  const listeners = new Map<string, (event?: unknown) => void>();
  const postMessage = vi.fn();
  const parent = { postMessage };
  let cookie = "";
  let cookieWrite = "";
  const page = {
    parent: {} as object,
    location: new URL("https://star.saandsa.art/r/7063?theme=dark"),
    get localStorage() {
      if (blocked) throw new Error("Storage disabled");
      return {
        getItem: (key: string) => values.get(key) ?? null,
        setItem: (key: string, value: string) => values.set(key, value),
      };
    },
    addEventListener: (name: string, listener: (event?: unknown) => void) => listeners.set(name, listener),
  };
  page.parent = framed ? parent : page;
  vi.stubGlobal("window", page);
  vi.stubGlobal("document", {
    documentElement: { dataset },
    referrer: framed ? `${moon}/watch/` : "",
    querySelector: () => null,
    get cookie() {
      if (blocked) throw new Error("Cookies disabled");
      return cookie;
    },
    set cookie(value: string) {
      if (blocked) throw new Error("Cookies disabled");
      cookieWrite = value;
      cookie = value.split(";")[0];
    },
  });
  return {
    dataset, values, parent, postMessage, page,
    get cookieWrite() { return cookieWrite; },
    setCookie: (theme: string) => { cookie = `lunaria_theme=${theme}`; },
    dispatch: (name: string, event?: unknown) => listeners.get(name)?.(event),
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("document title", () => {
  it("keeps room state compact and the product name first", () => {
    expect(composeDocumentTitle("7063", "Sharing")).toBe("Piik | 7063 · Sharing");
    expect(composeDocumentTitle()).toBe("Piik");
  });
});

describe("theme preference", () => {
  it.each([
    ["?theme=light", "dark", "dark", "light"],
    ["?theme=DARK", "light", "dark", "light"],
    ["", "invalid", "light", "light"],
    ["", "dark", "light", "dark"],
    ["", "invalid", "invalid", "dark"],
    ["", "blocked", "blocked", "dark"],
  ])("bootstraps %s with cookie %s and storage %s", (search, cookie, stored, expected) => {
    const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
    const script = html.match(/<script>([\s\S]*?)<\/script>/)?.[1];
    const dataset: Record<string, string> = {};
    runInNewContext(script!, {
      document: {
        documentElement: { dataset },
        querySelector: () => ({}),
        get cookie() {
          if (cookie === "blocked") throw new Error("Cookies disabled");
          return `unrelated=true; lunaria_theme=${cookie}`;
        },
      },
      location: { search },
      localStorage: { getItem: () => {
        if (stored === "blocked") throw new Error("Storage disabled");
        return stored;
      } },
      URLSearchParams,
    });
    expect(dataset.theme).toBe(expected);
  });

  it("applies storage and shared-cookie changes without reapplying the bootstrap URL", async () => {
    const mock = mockPage();
    mock.setCookie("light");
    mock.values.set("libretv-theme", "dark");
    const theme = await import("../src/client/ui/theme.ts");
    theme.initTheme();
    mock.dispatch("pageshow");
    expect(mock.dataset.theme).toBe("dark");
    mock.values.set("libretv-theme", "light");
    mock.dispatch("storage", { key: "libretv-theme" });
    expect(mock.dataset.theme).toBe("light");
    mock.setCookie("dark");
    mock.dispatch("focus");
    expect(mock.dataset.theme).toBe("dark");
    mock.setCookie("light");
    mock.dispatch("pageshow");
    expect(mock.dataset.theme).toBe("light");
  });

  it("accepts only an allowed parent and sends local changes without echoing", async () => {
    const mock = mockPage({ framed: true });
    const theme = await import("../src/client/ui/theme.ts");
    theme.initTheme();
    const dispatch = (origin: string, source: unknown, value: string) =>
      mock.dispatch("message", { origin, source, data: { type: "lunaria-theme", theme: value } });
    const subscriber = vi.fn();
    theme.subscribeTheme(subscriber);
    dispatch(`${moon}.invalid`, mock.parent, "light");
    dispatch(moon, {}, "light");
    dispatch(moon, mock.parent, "system");
    expect(mock.dataset.theme).toBe("dark");
    expect(subscriber).not.toHaveBeenCalled();
    dispatch(moon, mock.parent, "light");
    expect(mock.dataset.theme).toBe("light");
    expect(mock.postMessage).not.toHaveBeenCalled();
    expect(subscriber).toHaveBeenCalledTimes(1);
    theme.applyTheme("dark");
    expect(mock.values.get("libretv-theme")).toBe("dark");
    expect(mock.values.get("piik:ui-theme")).toBe("dark");
    expect(mock.cookieWrite).toContain("lunaria_theme=dark; Path=/");
    expect(mock.cookieWrite).toContain("Domain=.saandsa.art; Secure");
    expect(mock.postMessage).toHaveBeenCalledExactlyOnceWith({ type: "lunaria-theme", theme: "dark" }, moon);
  });

  it("keeps a local choice even when storage and cookies are blocked", async () => {
    const mock = mockPage({ blocked: true });
    const theme = await import("../src/client/ui/theme.ts");
    theme.initTheme();
    theme.applyTheme("light");
    mock.dispatch("focus");
    expect(theme.currentThemePreference()).toBe("light");
    expect(mock.dataset.theme).toBe("light");
  });
});
