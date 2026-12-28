import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { downloadRunZip } from "@/lib/api/runs";

const fetchMock = vi.fn<typeof fetch>();

describe("authenticated compilation download", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    window.sessionStorage.setItem("skillforge_access_token", "download-token");
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockResolvedValue(new Response(new Blob(["zip-data"]), {
      status: 200,
      headers: {
        "content-type": "application/zip",
        "content-disposition": "attachment; filename=skill.zip",
      },
    }));
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: vi.fn(() => "blob:test") });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: vi.fn() });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("requests the ZIP endpoint with the bearer token and saves the archive", async () => {
    await downloadRunZip("compile-run-1");

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toContain("/api/v1/runs/compile-run-1/download");
    expect(new Headers(init?.headers).get("authorization")).toBe("Bearer download-token");
    expect(HTMLAnchorElement.prototype.click).toHaveBeenCalledOnce();
  });
});

