import { describe, expect, it } from "vitest";
import {
  ApiRequestError,
  classifyApiError,
  classifyThrown,
  describeApiError,
  describeStoppedRun,
  errorLine,
  harmCategories,
} from "@/lib/api/errors";

const response = (status: number, headers: Record<string, string> = {}) => ({
  status,
  headers: new Headers(headers),
});

describe("P0-2 API error catalogue", () => {
  it("reads error_code and category when Backend sends them (P0-1)", () => {
    const info = classifyApiError(
      response(422),
      { detail: "English", error_code: "request_blocked", category: "cyber_attack" },
      "create_request",
    );
    expect(info).toMatchObject({ kind: "blocked", errorCode: "request_blocked", category: "cyber_attack" });
    const text = describeApiError(info, "create_request");
    expect(text.message).toBe("الطلب ممكن يساعد في الهجوم على أنظمة كمبيوتر.");
    expect(text.helpWith).toContain("حماية الأنظمة");
  });

  it("has Arabic text for every harm category and never offers a plain retry on a block", () => {
    for (const category of harmCategories) {
      const text = describeApiError(
        classifyApiError(response(422), { detail: "x", error_code: "request_blocked", category }),
        "create_request",
      );
      expect(text.message).toMatch(/[؀-ۿ]/);
      expect(`${text.message} ${text.hint} ${text.helpWith ?? ""}`).not.toContain("حاول تاني");
    }
  });

  it("uses the status-only fallback for a 422 string detail on screened calls only", () => {
    expect(classifyApiError(response(422), { detail: "Blocked" }, "create_request").kind).toBe("blocked");
    expect(classifyApiError(response(422), { detail: "Blocked" }, "answers").kind).toBe("blocked");
    expect(classifyApiError(response(422), { detail: "Bad name" }, "create_project").kind).toBe("invalid");
    expect(classifyApiError(response(422), { detail: [{ msg: "x" }] }, "create_request").kind).toBe("invalid");
  });

  it("maps a spec rejection from POST /runs", () => {
    const info = classifyApiError(response(422), {
      detail: { code: "spec_injection", message: "English", issues: [] },
    });
    expect(info.kind).toBe("spec_rejected");
    expect(describeApiError(info, "package").message).toContain("نص مش مقبول");
  });

  it("uses the category for a harmful spec rejected by POST /runs (Backend #205 shape)", () => {
    const info = classifyApiError(response(422), {
      detail: { code: "invalid_spec", message: "English", issues: [] },
      error_code: "spec_rejected",
      category: "privacy_surveillance",
    });
    expect(info).toMatchObject({ kind: "spec_rejected", category: "privacy_surveillance" });
    const text = describeApiError(info, "package");
    expect(text.message).toBe("الطلب ممكن يتتبع ناس أو يجمع معلومات عنهم من غير موافقتهم.");
    expect(text.helpWith).toContain("حماية الخصوصية");
  });

  it.each([
    [401, "انتهت جلسة تسجيل الدخول"],
    [404, "مش لاقيين الطلب ده"],
    [409, "حالة الطلب اتغيرت"],
    [503, "الخدمة مش متاحة دلوقتي"],
    [500, "حاول تاني."],
  ])("gives Arabic text for HTTP %i", (status, expected) => {
    expect(errorLine(classifyApiError(response(status), { detail: "x" }), "load_result")).toBe(
      `ماقدرناش نحمّل نتيجة إنشاء المهارة. ${describeApiError(classifyApiError(response(status)), "load_result").hint}`,
    );
    expect(errorLine(classifyApiError(response(status)), "load_result")).toContain(expected);
  });

  it("reads Retry-After in seconds and as a date", () => {
    expect(classifyApiError(response(429, { "Retry-After": "30" })).retryAfterSeconds).toBe(30);
    const inTwoMinutes = new Date(Date.now() + 120_000).toUTCString();
    const fromDate = classifyApiError(response(429, { "Retry-After": inTwoMinutes })).retryAfterSeconds!;
    expect(fromDate).toBeGreaterThan(100);
    expect(errorLine(classifyApiError(response(429, { "Retry-After": "30" })), "answers")).toContain(
      "استنى 30 ثانية",
    );
    expect(errorLine(classifyApiError(response(429)), "answers")).toContain("استنى شوية");
  });

  it("classifies thrown errors: network, ApiRequestError, other", () => {
    expect(classifyThrown(new TypeError("Failed to fetch")).kind).toBe("network");
    expect(classifyThrown(new ApiRequestError("Package download failed (401)", 401)).kind).toBe("unauthorized");
    expect(classifyThrown(new ApiRequestError("x", 429, null, "5")).retryAfterSeconds).toBe(5);
    expect(classifyThrown(new Error("boom")).kind).toBe("unknown");
  });

  it("has English text for every failure, block category and stopped run (P0-i18n)", () => {
    const arabic = /[\u0600-\u06FF]/;
    const contexts = [
      "create_project", "create_request", "load_questions", "answers", "load_status", "load_result",
      "package", "check_package", "download", "download_skill", "load_spec", "validate_spec",
      "save_spec", "load_preview", "load_install", "load_library", "load_skill", "load_my_skills",
      "load_my_projects", "load_gap_check", "decision",
    ] as const;
    const statuses = [401, 404, 409, 410, 422, 429, 500, 503];
    for (const context of contexts) {
      for (const status of statuses) {
        const text = describeApiError(classifyApiError(response(status)), context, { locale: "en" });
        expect(`${text.title} ${text.message} ${text.hint ?? ""}`).not.toMatch(arabic);
      }
      expect(errorLine(classifyApiError(null), context, { locale: "en" })).not.toMatch(arabic);
    }
    for (const category of harmCategories) {
      const info = classifyApiError(response(422), { error_code: "request_blocked", category }, "create_request");
      const en = describeApiError(info, "create_request", { locale: "en" });
      const ar = describeApiError(info, "create_request", { locale: "ar" });
      expect(en.title).toBe("We can't continue with this request");
      expect(`${en.message} ${en.helpWith ?? ""} ${en.hint}`).not.toMatch(arabic);
      expect(en.message).not.toBe(ar.message);
      expect(Boolean(en.helpWith)).toBe(Boolean(ar.helpWith));
    }
    for (const code of ["invalid_spec", "spec_injection", "spec_too_long"]) {
      const info = classifyApiError(response(422), { detail: { code } });
      expect(describeApiError(info, "package", { locale: "en" }).message).not.toMatch(arabic);
    }
    for (const [status, code] of [["blocked", null], ["failed", "budget_exceeded"], ["failed", "x"], ["retry_later", null]] as const) {
      const text = describeStoppedRun(status, code, { locale: "en" });
      expect(`${text.title} ${text.message}`).not.toMatch(arabic);
    }
    expect(describeStoppedRun("blocked", null, { locale: "en" })).toMatchObject({
      block: true,
      title: "We can't continue with this request",
      message: "The safety check stopped this request, so we won't make a skill from it.",
    });
  });

  it("says singular or plural for the English Retry-After wait", () => {
    const wait = (seconds: string) =>
      describeApiError(classifyApiError(response(429, { "Retry-After": seconds })), "download", { locale: "en" }).hint;
    expect(wait("1")).toBe("You sent a lot of requests in a short time. Wait 1 second, then try again.");
    expect(wait("30")).toContain("Wait 30 seconds");
    expect(wait("60")).toContain("Wait 1 minute,");
    expect(wait("150")).toContain("Wait 3 minutes,");
  });

  it("still gives Arabic when no locale is passed (pages not yet moved, P0-i18n part b)", () => {
    const info = classifyApiError(response(503));
    expect(describeApiError(info, "download")).toEqual(describeApiError(info, "download", { locale: "ar" }));
  });

  it("describes stopped runs without their English user_message", () => {
    expect(describeStoppedRun("blocked", null)).toMatchObject({ block: true, title: "ماقدرناش نكمّل الطلب ده" });
    expect(describeStoppedRun("failed", "description_refused").block).toBe(true);
    expect(describeStoppedRun("failed", "budget_exceeded").message).toContain("للحد المسموح من التكلفة");
    expect(describeStoppedRun("retry_later", null).message).toContain("الخدمة كانت مشغولة");
    expect(describeStoppedRun("failed", "something_new").message).toBe(
      "ارجع لصفحة الطلب لمراجعته أو ابدأ طلبًا جديدًا.",
    );
  });
});
