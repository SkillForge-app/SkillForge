import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { downloadRegistryPackage } from "@/lib/api/registry";
import { ApiRequestError, classifyThrown } from "@/lib/api/errors";
import { packagePlatforms } from "@/lib/platforms";

const fetchMock = vi.fn<typeof fetch>();

describe("registry package download", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    window.sessionStorage.setItem("skillforge_access_token", "download-token");
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      value: vi.fn(() => "blob:test"),
    });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: vi.fn() });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("asks for the version's package for one platform, with the bearer token", async () => {
    fetchMock.mockResolvedValue(
      new Response(new Blob(["zip-data"]), {
        status: 200,
        headers: {
          "content-type": "application/zip",
          "content-disposition": 'attachment; filename="demo-skill-v2-codex.zip"',
        },
      }),
    );

    await downloadRegistryPackage("skill-1", 2, "codex");

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0]!;
    const parsed = new URL(String(url));
    expect(parsed.pathname).toBe("/api/v1/registry/skills/skill-1/versions/2/package");
    expect(parsed.searchParams.get("platform")).toBe("codex");
    expect(new Headers(init?.headers).get("authorization")).toBe("Bearer download-token");
    expect(HTMLAnchorElement.prototype.click).toHaveBeenCalledOnce();
  });

  it.each([
    [401, "unauthorized"],
    [404, "not_found"],
    [409, "conflict"],
    [410, "gone"],
    [422, "invalid"],
  ])("throws ApiRequestError on %s, classified as %s", async (status, kind) => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ detail: "English detail" }), {
        status,
        headers: { "content-type": "application/json" },
      }),
    );

    const caught = await downloadRegistryPackage("skill-1", 1, "claude_code").catch(
      (error: unknown) => error,
    );

    expect(caught).toBeInstanceOf(ApiRequestError);
    expect((caught as ApiRequestError).status).toBe(status);
    expect(classifyThrown(caught, "download_skill").kind).toBe(kind);
    expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
  });
});

describe("packagePlatforms", () => {
  it("maps spec targets to package platforms, once each, in order, and drops unknown ones", () => {
    expect(packagePlatforms(["claude", "codex", "claude_code", "other", "generic"])).toEqual([
      "claude_code",
      "codex",
      "generic",
    ]);
  });
});
