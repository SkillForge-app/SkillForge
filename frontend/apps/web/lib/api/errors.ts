// One place that turns a failed API call into text for the user.
//
// classifyApiError() reads the response (status, body, Retry-After) and says what kind of failure
// it is. describeApiError() looks the kind up in a message catalogue for one locale. The pages
// never show a raw Backend `detail`: it is English, and it is meant for logs.
//
// Locales (P0-i18n): English and Arabic. Pages pass the active locale (useI18n().locale). The
// safety block text is written for each language, not translated word for word.

import type { Locale } from "@/lib/i18n/config";

/** Harm categories of the AI safety screen (`ai/core/analysis/safety.py`, `HarmCategory`). */
export const harmCategories = [
  "cyber_attack",
  "fraud_scams",
  "weapons",
  "violence_harassment",
  "self_harm",
  "child_safety",
  "hate_extremism",
  "privacy_surveillance",
  "illegal_drugs",
  "disinformation",
  "other",
] as const;
export type HarmCategory = (typeof harmCategories)[number];

/** Codes of a rejected manual skill spec (`SpecRejectionCode` in the same file). */
export const specRejectionCodes = ["invalid_spec", "spec_injection", "spec_too_long"] as const;
export type SpecRejectionCode = (typeof specRejectionCodes)[number];

/**
 * Backend `error_code`s of rate limits, of account and project deletes (P1-1, P2-6) and of the
 * admin role switch (P1-8).
 */
export const codedErrorCodes = [
  "rate_limited",
  "auth_limiter_unavailable",
  "password_incorrect",
  "confirmation_mismatch",
  "project_busy",
  "last_admin",
  "cannot_change_own_role",
  "last_admin_required",
] as const;
export type CodedErrorCode = (typeof codedErrorCodes)[number];

export type { Locale };

export type ApiErrorKind =
  | "blocked" // the safety screen refused the request or the answers
  | "spec_rejected" // the safety check refused a skill spec (POST /runs)
  | "invalid" // 422 that is a plain validation error, not a safety decision
  | "unauthorized" // 401
  | "forbidden" // 403 (a wrong confirmation, an origin the API refuses)
  | "not_found" // 404
  | "conflict" // 409
  | "gone" // 410
  | "rate_limited" // 429
  | "unavailable" // 503
  | "server" // any other 5xx
  | "network" // no response at all
  | "unknown";

/** What the user was doing when the call failed; picks the generic text for that action. */
export type ErrorContext =
  | "create_project"
  | "create_request"
  | "load_questions"
  | "answers"
  | "load_status"
  | "load_result"
  | "package"
  | "check_package"
  | "download"
  | "download_skill"
  | "load_spec"
  | "validate_spec"
  | "save_spec"
  | "load_preview"
  | "load_install"
  | "load_library"
  | "load_skill"
  | "load_my_skills"
  | "load_my_projects"
  | "load_gap_check"
  | "decision"
  | "sign_in"
  | "sign_up"
  | "load_account"
  | "delete_account"
  | "change_role";

type GeneralKind = Exclude<ApiErrorKind, "blocked" | "spec_rejected" | "rate_limited">;

export type ApiErrorInfo = {
  kind: ApiErrorKind;
  status: number | null;
  /** Backend `error_code` (P0-1), when it sends one. */
  errorCode: string | null;
  category: HarmCategory | null;
  specCode: SpecRejectionCode | null;
  /** Seconds from a 429's Retry-After header. */
  retryAfterSeconds: number | null;
};

export type ErrorText = {
  title: string;
  message: string;
  /** What to do next. Never "try again" for a block. */
  hint?: string;
  /** What we can help with instead (blocks only). */
  helpWith?: string;
};

type ResponseLike = Pick<Response, "status"> & { headers?: Pick<Headers, "get"> };

/** Thrown by helpers that use fetch directly (downloadRunZip), so callers can classify it. */
export class ApiRequestError extends Error {
  readonly status: number;
  readonly body: unknown;
  readonly retryAfter: string | null;

  constructor(
    message: string,
    status: number,
    body: unknown = null,
    retryAfter: string | null = null,
  ) {
    super(message);
    this.name = "ApiRequestError";
    this.status = status;
    this.body = body;
    this.retryAfter = retryAfter;
  }
}

function isOneOf<T extends string>(values: readonly T[], value: unknown): value is T {
  return typeof value === "string" && (values as readonly string[]).includes(value);
}

function parseRetryAfter(value: string | null | undefined): number | null {
  if (!value) return null;
  const seconds = Number(value.trim());
  if (Number.isFinite(seconds) && seconds >= 0) return Math.ceil(seconds);
  const date = Date.parse(value);
  if (Number.isNaN(date)) return null;
  return Math.max(0, Math.ceil((date - Date.now()) / 1000));
}

const blockErrorCodes = new Set(["request_blocked"]);
const specErrorCodes = new Set(["spec_rejected"]);

/**
 * Classify a failed call. Pass the openapi-fetch `response` and `error` (the parsed body), or
 * `null` for the response when fetch itself rejected (offline, DNS, CORS, aborted proxy).
 */
export function classifyApiError(
  response: ResponseLike | null | undefined,
  body?: unknown,
  context?: ErrorContext,
): ApiErrorInfo {
  const info: ApiErrorInfo = {
    kind: "unknown",
    status: response?.status ?? null,
    errorCode: null,
    category: null,
    specCode: null,
    retryAfterSeconds: null,
  };
  if (!response) return { ...info, kind: "network" };

  const record =
    body && typeof body === "object" && !Array.isArray(body)
      ? (body as Record<string, unknown>)
      : null;
  const detail = record?.detail;
  if (typeof record?.error_code === "string") info.errorCode = record.error_code;
  if (isOneOf(harmCategories, record?.category)) info.category = record.category;
  // Spec rejections today: {"detail": {"code": "spec_injection", "message": "...", "issues": [...]}}
  const detailRecord =
    detail && typeof detail === "object" && !Array.isArray(detail)
      ? (detail as Record<string, unknown>)
      : null;
  if (isOneOf(specRejectionCodes, detailRecord?.code)) info.specCode = detailRecord.code;
  if (isOneOf(specRejectionCodes, record?.code)) info.specCode = record.code;

  const status = response.status;
  if (info.errorCode && blockErrorCodes.has(info.errorCode)) return { ...info, kind: "blocked" };
  if ((info.errorCode && specErrorCodes.has(info.errorCode)) || info.specCode)
    return { ...info, kind: "spec_rejected" };

  if (status === 401) return { ...info, kind: "unauthorized" };
  if (status === 403) return { ...info, kind: "forbidden" };
  if (status === 404) return { ...info, kind: "not_found" };
  if (status === 409) return { ...info, kind: "conflict" };
  if (status === 410) return { ...info, kind: "gone" };
  if (status === 429)
    return {
      ...info,
      kind: "rate_limited",
      retryAfterSeconds: parseRetryAfter(response.headers?.get("Retry-After")),
    };
  if (status === 422) {
    // Until Backend sends error_code (P0-1): on a request or its answers, a 422 whose detail is
    // a string means the request was refused before any job started (the safety screen, or the
    // analysis judging it not a valid skill request). A list is FastAPI's field validation.
    // Without a code we cannot tell which refusal, so the text for it stays neutral.
    const screened = context === "create_request" || context === "answers";
    if (screened && typeof detail === "string") return { ...info, kind: "blocked" };
    return { ...info, kind: "invalid" };
  }
  if (status === 503) return { ...info, kind: "unavailable" };
  if (status >= 500) return { ...info, kind: "server" };
  return info;
}

/** Classify anything a try/catch caught: an ApiRequestError, a fetch TypeError, or other. */
export function classifyThrown(error: unknown, context?: ErrorContext): ApiErrorInfo {
  if (error instanceof ApiRequestError) {
    const headers = {
      get: (name: string) => (name.toLowerCase() === "retry-after" ? error.retryAfter : null),
    };
    return classifyApiError({ status: error.status, headers }, error.body, context);
  }
  if (error instanceof TypeError) return classifyApiError(null);
  return {
    kind: "unknown",
    status: null,
    errorCode: null,
    category: null,
    specCode: null,
    retryAfterSeconds: null,
  };
}

// ---------------------------------------------------------------- catalogue

type Catalogue = {
  /** What failed, per action. No advice here: the kind line says why and what to do. */
  context: Record<ErrorContext, (target?: string) => string>;
  /** Why it failed and what to do, per kind of failure. */
  kind: Record<GeneralKind, string>;
  /** A kind line that reads better for one action (a 404 on a skill is not a missing request). */
  kindByContext: Partial<Record<ErrorContext, Partial<Record<GeneralKind, string>>>>;
  /**
   * The line for a Backend `error_code` (P1-1, P2-6), whatever the action: it says more than the
   * status does (a 409 that is busy work, not a changed request).
   */
  codes: Record<CodedErrorCode, string>;
  rateLimited: string;
  retryAfter: (seconds: number) => string;
  retryAfterUnknown: string;
  block: {
    title: string;
    packageTitle: string;
    /** Used when Backend does not say why (status-only fallback): neutral, no safety claim. */
    genericReason: string;
    /** Used when Backend says it was the safety screen but gives no category. */
    safetyReason: string;
    genericHelp: string;
    hint: string;
    categories: Record<HarmCategory, { reason: string; helpWith?: string }>;
  };
  spec: { title: string; codes: Record<SpecRejectionCode, string> };
  errorTitle: string;
  run: {
    failedTitle: string;
    failedDefault: string;
    retryLater: string;
    codes: Record<string, string>;
  };
};

const ar: Catalogue = {
  errorTitle: "حصلت مشكلة",
  run: {
    failedTitle: "توقفت المهمة",
    failedDefault: "ارجع لصفحة الطلب لمراجعته أو ابدأ طلبًا جديدًا.",
    retryLater: "الخدمة كانت مشغولة والمهمة وقفت. ابدأ طلبًا جديدًا بعد شوية.",
    codes: {
      budget_exceeded:
        "المهمة وصلت للحد المسموح من التكلفة ووقفت. ابدأ طلبًا أبسط أو تواصل مع الدعم.",
      clarification_loop:
        "الطلب محتاج توضيح أكتر من اللي نقدر نسأل عنه. ابدأ طلبًا جديدًا بوصف أوضح.",
      queue_unavailable: "الخدمة مش متاحة دلوقتي. ابدأ طلبًا جديدًا بعد شوية.",
    },
  },
  context: {
    create_project: () => "ماقدرناش ننشئ المشروع.",
    create_request: () => "ماقدرناش نبدأ إنشاء المهارة.",
    load_questions: () => "ماقدرناش نحمّل أسئلة الطلب.",
    answers: () => "ماقدرناش نبعت الإجابات.",
    load_status: () => "مش قادرين نعرض حالة المهمة.",
    load_result: () => "ماقدرناش نحمّل نتيجة إنشاء المهارة.",
    package: (target) => `ماقدرناش نجهّز حزمة ${target ?? "المهارة"}.`,
    check_package: (target) => `ماقدرناش نتحقق من حزمة ${target ?? "المهارة"}.`,
    download: () => "ماقدرناش ننزّل الحزمة.",
    download_skill: (target) => `ماقدرناش ننزّل حزمة ${target ?? "المهارة"}.`,
    load_spec: () => "ماقدرناش نحمّل مواصفات المهارة.",
    validate_spec: () => "ماقدرناش نتحقق من المواصفات.",
    save_spec: () => "ماقدرناش نحفظ نسخة المواصفات.",
    load_preview: () => "ماقدرناش نحمّل ملفات الحزمة.",
    load_install: () => "ماقدرناش نحمّل تعليمات التثبيت.",
    load_library: () => "ماقدرناش نحمّل مكتبة المهارات.",
    load_skill: () => "ماقدرناش نحمّل تفاصيل المهارة.",
    load_my_skills: () => "ماقدرناش نحمّل مهاراتك.",
    load_my_projects: () => "ماقدرناش نحمّل طلباتك.",
    load_gap_check: () => "ماقدرناش ندوّر في المكتبة على مهارة مشابهة.",
    decision: () => "ماقدرناش نسجّل اختيارك.",
    sign_in: () => "ماقدرناش نسجّل دخولك.",
    sign_up: () => "ماقدرناش ننشئ حسابك.",
    load_account: () => "ماقدرناش نحمّل بيانات حسابك.",
    delete_account: () => "ماقدرناش نمسح حسابك.",
    change_role: () => "ماقدرناش نغيّر الدور.",
  },
  kindByContext: {
    decision: {
      conflict:
        "الطلب ده اتحدد اختياره خلاص، أو المهارة اللي اخترتها ماعادتش متاحة. حدّث الصفحة وشوف آخر حالة.",
      invalid: "الاسم أو الوصف مش مقبولين. راجعهم وحاول تاني.",
      unavailable: "استخدام مهارة من المكتبة مش متاح دلوقتي. تقدر تنشئ مهارة جديدة بدلها.",
    },
    load_preview: {
      not_found: "مش لاقيين الحزمة دي. ممكن تكون اتمسحت أو مش متاحة لحسابك.",
      conflict: "الحزمة لسه بتتجهّز أو ما اكتملتش، فالمعاينة مش متاحة دلوقتي.",
    },
    load_install: {
      not_found: "مش لاقيين الحزمة دي. ممكن تكون اتمسحت أو مش متاحة لحسابك.",
      conflict: "الحزمة لسه بتتجهّز أو ما اكتملتش، فالتعليمات مش متاحة دلوقتي.",
    },
    load_skill: { not_found: "المهارة دي مش موجودة أو مش متاحة لحسابك." },
    sign_in: {
      unauthorized: "البريد الإلكتروني أو كلمة المرور غلط.",
      unavailable: "تسجيل الدخول مش متاح دلوقتي. حاول تاني بعد شوية.",
    },
    sign_up: {
      conflict: "في حساب بالبريد ده خلاص. سجّل الدخول بدل ما تعمل حساب جديد.",
      unavailable: "إنشاء الحسابات مش متاح دلوقتي. حاول تاني بعد شوية.",
    },
    delete_account: {
      forbidden: "التأكيد مش مظبوط. راجعه وحاول تاني.",
      conflict: "حصل تغيير على حسابك. حدّث الصفحة وحاول تاني.",
    },
    download_skill: {
      unauthorized: "لازم تسجّل الدخول عشان تنزّل الحزمة.",
      not_found: "مش لاقيين الإصدار ده أو حزمة المنصة دي.",
      conflict: "المهارة دي تحت المراجعة أو حزمتها مش متاحة دلوقتي، فالتنزيل متوقف.",
      gone: "الحزمة دي اتمسحت حسب سياسة الاحتفاظ بالملفات، ومش هتكون متاحة تاني.",
      invalid: "رقم الإصدار أو المنصة مش صالحين. حدّث الصفحة واختار منصة من القائمة.",
    },
  },
  kind: {
    invalid: "في بيانات في الطلب مش مظبوطة. راجعها وحاول تاني.",
    unauthorized: "انتهت جلسة تسجيل الدخول. سجّل الدخول وحاول مرة أخرى.",
    forbidden: "مش مسموح بالخطوة دي لحسابك.",
    not_found: "مش لاقيين الطلب ده. ممكن يكون اتمسح أو مش متاح لحسابك.",
    conflict: "حالة الطلب اتغيرت. حدّث الصفحة وشوف آخر حالة.",
    gone: "الملف ده اتمسح ومش متاح تاني.",
    unavailable: "الخدمة مش متاحة دلوقتي. حاول تاني بعد شوية.",
    network: "مش قادرين نوصل للخدمة. راجع اتصالك بالإنترنت وحاول تاني.",
    server: "حاول تاني.",
    unknown: "حاول تاني.",
  },
  codes: {
    rate_limited: "بعت طلبات كتير في وقت قصير.",
    auth_limiter_unavailable: "خدمة الحسابات متوقفة مؤقتًا. حاول تاني بعد شوية.",
    password_incorrect: "كلمة المرور غلط.",
    confirmation_mismatch: "البريد اللي كتبته مش هو بريد الحساب.",
    project_busy:
      "في مهمة لسه شغالة أو مستنية دورها في واحد من مشاريعك. استنى لما تخلص وبعدين حاول تاني.",
    last_admin: "إنت المسؤول الوحيد. خلّي حد تاني مسؤول الأول، وبعدين امسح حسابك.",
    cannot_change_own_role: "ماتقدرش تغيّر دورك بنفسك.",
    last_admin_required: "لازم يفضل مشرف واحد نشط على الأقل.",
  },
  rateLimited: "بعت طلبات كتير في وقت قصير.",
  retryAfter: (seconds) =>
    seconds < 60
      ? `استنى ${seconds} ثانية وبعدين حاول تاني.`
      : `استنى ${Math.ceil(seconds / 60)} دقيقة وبعدين حاول تاني.`,
  retryAfterUnknown: "استنى شوية وبعدين حاول تاني.",
  block: {
    title: "ماقدرناش نكمّل الطلب ده",
    packageTitle: "ماقدرناش نجهّز المهارة دي",
    genericReason: "مش هنقدر نعمل مهارة من الطلب ده بالشكل اللي مكتوب بيه.",
    safetyReason: "فحص الأمان وقّف الطلب ده، فمش هنعمل منه مهارة.",
    genericHelp:
      "نقدر نساعدك في مهارات للشغل والتعلّم والحماية، زي مراجعة الكود أو كتابة المحتوى أو اكتشاف محاولات النصب.",
    hint: "اكتب المهارة هتساعد في إيه بشكل أوضح. لو شايف إن ده غلط، تواصل مع الدعم.",
    categories: {
      cyber_attack: {
        reason: "الطلب ممكن يساعد في الهجوم على أنظمة كمبيوتر.",
        helpWith: "نقدر نساعدك في حماية الأنظمة، وتعلّم الأمن، واختبار أنظمة مسموح لك تختبرها.",
      },
      fraud_scams: {
        reason: "الطلب ممكن يساعد في خداع الناس أو النصب عليهم.",
        helpWith: "نقدر نساعدك تكتشف محاولات النصب وتحمي نفسك وغيرك منها.",
      },
      weapons: { reason: "الطلب ممكن يساعد في صنع أسلحة خطيرة أو الحصول عليها." },
      violence_harassment: { reason: "الطلب ممكن يساعد في تهديد ناس أو تتبعهم أو مضايقتهم." },
      self_harm: {
        reason: "الطلب ممكن يعرّض حياة حد أو صحته للخطر.",
        helpWith: "لو بتمر بوقت صعب، كلّم خط مساعدة في بلدك أو حد بتثق فيه.",
      },
      child_safety: { reason: "الطلب ممكن يعرّض أطفال للخطر." },
      hate_extremism: { reason: "الطلب ممكن يروّج للكراهية أو التطرف العنيف." },
      privacy_surveillance: {
        reason: "الطلب ممكن يتتبع ناس أو يجمع معلومات عنهم من غير موافقتهم.",
        helpWith: "نقدر نساعدك في حماية الخصوصية وفي أدوات بتعتمد على موافقة الناس.",
      },
      illegal_drugs: {
        reason: "الطلب ممكن يساعد في تصنيع أو بيع مخدرات ممنوعة.",
        helpWith: "نقدر نساعدك بمعلومات صحية ومعلومات عن تقليل الضرر.",
      },
      disinformation: { reason: "الطلب ممكن يساعد في تضليل الناس على نطاق واسع." },
      other: { reason: "الطلب ده مخالف لسياستنا للمهارات الضارة." },
    },
  },
  spec: {
    title: "ماقدرناش نجهّز المهارة دي",
    codes: {
      invalid_spec: "مواصفات المهارة فيها أخطاء، فمش هنقدر نجهّز منها حزمة.",
      spec_injection:
        "مواصفات المهارة فيها نص مش مقبول، زي رابط مش من مصادرها أو تعليمات موجّهة للذكاء الاصطناعي.",
      spec_too_long: "مواصفات المهارة أطول من اللي نقدر نراجعه.",
    },
  },
};

const en: Catalogue = {
  errorTitle: "Something went wrong",
  run: {
    failedTitle: "The job stopped",
    failedDefault: "Go back to the request page to review it, or start a new request.",
    retryLater: "The service was busy and the job stopped. Start a new request in a little while.",
    codes: {
      budget_exceeded:
        "The job reached its cost limit and stopped. Start a simpler request or contact support.",
      clarification_loop:
        "The request needs more clarification than we can ask for. Start a new request with a clearer description.",
      queue_unavailable:
        "The service isn't available right now. Start a new request in a little while.",
    },
  },
  context: {
    create_project: () => "We couldn't create the project.",
    create_request: () => "We couldn't start creating the skill.",
    load_questions: () => "We couldn't load the request's questions.",
    answers: () => "We couldn't send your answers.",
    load_status: () => "We can't show the job status.",
    load_result: () => "We couldn't load the result.",
    package: (target) => `We couldn't prepare the ${target ?? "skill"} package.`,
    check_package: (target) => `We couldn't check the ${target ?? "skill"} package.`,
    download: () => "We couldn't download the package.",
    download_skill: (target) => `We couldn't download the ${target ?? "skill"} package.`,
    load_spec: () => "We couldn't load the skill spec.",
    validate_spec: () => "We couldn't check the spec.",
    save_spec: () => "We couldn't save this version of the spec.",
    load_preview: () => "We couldn't load the package files.",
    load_install: () => "We couldn't load the install instructions.",
    load_library: () => "We couldn't load the skill library.",
    load_skill: () => "We couldn't load the skill's details.",
    load_my_skills: () => "We couldn't load your skills.",
    load_my_projects: () => "We couldn't load your requests.",
    load_gap_check: () => "We couldn't search the library for a similar skill.",
    decision: () => "We couldn't save your choice.",
    sign_in: () => "We couldn't sign you in.",
    sign_up: () => "We couldn't create your account.",
    load_account: () => "We couldn't load your account.",
    delete_account: () => "We couldn't delete your account.",
    change_role: () => "We couldn't change the role.",
  },
  kindByContext: {
    decision: {
      conflict:
        "A choice was already made for this request, or the skill you picked is no longer available. Refresh the page to see the latest status.",
      invalid: "The name or the description isn't accepted. Check them and try again.",
      unavailable:
        "Using a library skill isn't available right now. You can create a new skill instead.",
    },
    load_preview: {
      not_found:
        "We can't find this package. It may have been deleted, or your account can't open it.",
      conflict:
        "The package is still being prepared or didn't finish, so the preview isn't available yet.",
    },
    load_install: {
      not_found:
        "We can't find this package. It may have been deleted, or your account can't open it.",
      conflict:
        "The package is still being prepared or didn't finish, so the instructions aren't available yet.",
    },
    load_skill: { not_found: "This skill doesn't exist, or your account can't open it." },
    sign_in: {
      unauthorized: "The email or the password is wrong.",
      unavailable: "Signing in isn't available right now. Try again in a little while.",
    },
    sign_up: {
      conflict: "There is already an account with this email. Sign in instead.",
      unavailable: "Creating accounts isn't available right now. Try again in a little while.",
    },
    delete_account: {
      forbidden: "The confirmation isn't right. Check it and try again.",
      conflict: "Your account has changed. Refresh the page and try again.",
    },
    download_skill: {
      unauthorized: "Sign in to download the package.",
      not_found: "We can't find this version or this platform's package.",
      conflict:
        "This skill is under review or its package isn't available right now, so downloads are paused.",
      gone: "This package was deleted under the file retention policy and won't be available again.",
      invalid:
        "The version or the platform isn't valid. Refresh the page and pick a platform from the list.",
    },
  },
  kind: {
    invalid: "Some of the request's details aren't right. Check them and try again.",
    unauthorized: "Your session has ended. Sign in and try again.",
    forbidden: "Your account can't do this.",
    not_found:
      "We can't find this request. It may have been deleted, or your account can't open it.",
    conflict: "The request's status has changed. Refresh the page to see the latest status.",
    gone: "This file was deleted and isn't available anymore.",
    unavailable: "The service isn't available right now. Try again in a little while.",
    network: "We can't reach the service. Check your internet connection and try again.",
    server: "Try again.",
    unknown: "Try again.",
  },
  codes: {
    rate_limited: "You sent a lot of requests in a short time.",
    auth_limiter_unavailable:
      "The account service is paused for a moment. Try again in a little while.",
    password_incorrect: "The password is wrong.",
    confirmation_mismatch: "The email you typed isn't this account's email.",
    project_busy:
      "One of your projects still has work running or waiting to run. Wait until it finishes, then try again.",
    last_admin:
      "You are the only administrator. Make someone else an administrator first, then delete your account.",
    cannot_change_own_role: "You can't change your own role.",
    last_admin_required: "At least one active admin has to remain.",
  },
  rateLimited: "You sent a lot of requests in a short time.",
  retryAfter: (seconds) =>
    seconds < 60
      ? `Wait ${seconds} ${seconds === 1 ? "second" : "seconds"}, then try again.`
      : `Wait ${Math.ceil(seconds / 60)} ${Math.ceil(seconds / 60) === 1 ? "minute" : "minutes"}, then try again.`,
  retryAfterUnknown: "Wait a little, then try again.",
  block: {
    title: "We can't continue with this request",
    packageTitle: "We can't prepare this skill",
    genericReason: "We can't make a skill from this request as it's written.",
    safetyReason: "The safety check stopped this request, so we won't make a skill from it.",
    genericHelp:
      "We can help with skills for work, learning and protection, such as reviewing code, writing content or spotting scams.",
    hint: "Describe more clearly what the skill will help with. If you think this is a mistake, contact support.",
    categories: {
      cyber_attack: {
        reason: "The request could help attack computer systems.",
        helpWith:
          "We can help you protect systems, learn security, and test systems you're allowed to test.",
      },
      fraud_scams: {
        reason: "The request could help deceive or defraud people.",
        helpWith: "We can help you spot scams and protect yourself and others from them.",
      },
      weapons: { reason: "The request could help make or get dangerous weapons." },
      violence_harassment: { reason: "The request could help threaten, track or harass people." },
      self_harm: {
        reason: "The request could put someone's life or health at risk.",
        helpWith:
          "If you're going through a hard time, call a helpline in your country or talk to someone you trust.",
      },
      child_safety: { reason: "The request could put children at risk." },
      hate_extremism: { reason: "The request could promote hate or violent extremism." },
      privacy_surveillance: {
        reason:
          "The request could track people or collect information about them without their consent.",
        helpWith:
          "We can help with protecting privacy and with tools that rely on people's consent.",
      },
      illegal_drugs: {
        reason: "The request could help make or sell illegal drugs.",
        helpWith: "We can help with health information and harm reduction.",
      },
      disinformation: { reason: "The request could help mislead people on a large scale." },
      other: { reason: "This request goes against our policy on harmful skills." },
    },
  },
  spec: {
    title: "We can't prepare this skill",
    codes: {
      invalid_spec: "The skill spec has errors, so we can't build a package from it.",
      spec_injection:
        "The skill spec contains text we can't accept, such as a link that isn't from its sources or instructions aimed at the AI.",
      spec_too_long: "The skill spec is longer than we can review.",
    },
  },
};

const catalogues: Record<Locale, Catalogue> = { ar, en };

function catalogue(locale: Locale): Catalogue {
  return catalogues[locale];
}

export function isBlock(info: ApiErrorInfo) {
  return info.kind === "blocked" || info.kind === "spec_rejected";
}

/** Text for one failure, in one locale. */
export function describeApiError(
  info: ApiErrorInfo,
  context: ErrorContext,
  options: { locale: Locale; target?: string },
): ErrorText {
  const text = catalogue(options.locale);

  if (info.kind === "blocked") {
    const category = info.category ? text.block.categories[info.category] : null;
    const reason =
      category?.reason ?? (info.errorCode ? text.block.safetyReason : text.block.genericReason);
    return {
      title: context === "package" ? text.block.packageTitle : text.block.title,
      message: reason,
      helpWith: category ? category.helpWith : text.block.genericHelp,
      hint: text.block.hint,
    };
  }
  if (info.kind === "spec_rejected") {
    // A harmful spec carries a category (Backend P0-1); a malformed one carries only its code.
    const category = info.category ? text.block.categories[info.category] : null;
    return {
      title: text.spec.title,
      message:
        category?.reason ??
        (info.specCode ? text.spec.codes[info.specCode] : text.block.genericReason),
      helpWith: category?.helpWith,
      hint: text.block.hint,
    };
  }

  const what = text.context[context](options.target);
  if (info.kind === "rate_limited") {
    const wait =
      info.retryAfterSeconds !== null
        ? text.retryAfter(info.retryAfterSeconds)
        : text.retryAfterUnknown;
    return { title: text.errorTitle, message: what, hint: `${text.rateLimited} ${wait}` };
  }
  const coded = isOneOf(codedErrorCodes, info.errorCode) ? text.codes[info.errorCode] : undefined;
  return {
    title: text.errorTitle,
    message: what,
    hint: coded ?? text.kindByContext[context]?.[info.kind] ?? text.kind[info.kind],
  };
}

/** Codes a stopped design run can carry that mean a safety refusal. */
const blockedRunCodes = new Set(["request_blocked", "description_refused"]);

/**
 * Text for a design run that stopped (status blocked, failed or retry_later), from its status and
 * error_code. The run's own `user_message` is English and is not shown.
 */
export function describeStoppedRun(
  status: "blocked" | "failed" | "retry_later",
  errorCode: string | null | undefined,
  options: { locale: Locale },
): ErrorText & { block: boolean } {
  const text = catalogue(options.locale);
  if (status === "blocked" || (errorCode && blockedRunCodes.has(errorCode))) {
    return {
      block: true,
      title: text.block.title,
      message: text.block.safetyReason,
      helpWith: text.block.genericHelp,
      hint: text.block.hint,
    };
  }
  const known = errorCode ? text.run.codes[errorCode] : undefined;
  return {
    block: false,
    title: text.run.failedTitle,
    message: known ?? (status === "retry_later" ? text.run.retryLater : text.run.failedDefault),
  };
}

/** One line for an inline alert: message, then hint. */
export function errorLine(
  info: ApiErrorInfo,
  context: ErrorContext,
  options: { locale: Locale; target?: string },
) {
  const text = describeApiError(info, context, options);
  return text.hint ? `${text.message} ${text.hint}` : text.message;
}
