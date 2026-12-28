import { describe, expect, it } from "vitest";
import {
  createSkillPackageDownloadedCommand,
  createSkillRatedCommand,
} from "@/lib/analytics/de12-draft";

const eventInput = {
  request_id: "4f1838b6-21bd-48a5-b865-7e2021d329c7",
  platform: "codex" as const,
};

describe("DE-12 draft frontend events", () => {
  it.each(["claude_code", "codex", "chatgpt", "generic"] as const)(
    "accepts the v5 platform %s for a single-platform event",
    (platform) => {
      expect(
        createSkillPackageDownloadedCommand({ ...eventInput, platform }).platform,
      ).toBe(platform);
    },
  );

  it("creates a download command with only allowlisted properties", () => {
    expect(createSkillPackageDownloadedCommand(eventInput)).toEqual({
      event_name: "skill_package_downloaded",
      platform: "codex",
      properties: { request_id: eventInput.request_id },
    });
  });

  it("creates a rating command without extra payload fields", () => {
    const rated = createSkillRatedCommand({ ...eventInput, rating: 5 });

    expect(rated).toEqual({
      event_name: "skill_rated",
      platform: "codex",
      properties: { request_id: eventInput.request_id, rating: 5 },
    });
    expect(JSON.stringify(rated)).not.toContain("user text");
  });

  it.each([0, 1.5, 6])("rejects a rating outside integer range: %s", (rating) => {
    expect(() => createSkillRatedCommand({ ...eventInput, rating })).toThrow(
      "rating must be an integer from 1 to 5",
    );
  });

  it("rejects invalid request identifiers", () => {
    expect(() =>
      createSkillPackageDownloadedCommand({ ...eventInput, request_id: "not-a-uuid" }),
    ).toThrow("request_id must be a UUID");
  });
});

