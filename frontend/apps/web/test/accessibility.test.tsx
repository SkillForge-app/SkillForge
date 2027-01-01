import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it, vi } from "vitest";

const registryMocks = vi.hoisted(() => ({
  listPublic: vi.fn(),
  searchPublic: vi.fn(),
  get: vi.fn(),
  listMine: vi.fn(),
  listVersions: vi.fn(),
  ratingSummary: vi.fn(),
}));

vi.mock("@/lib/api/registry", () => ({ registryApi: () => registryMocks }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
}));

import AuthForm from "@/app/auth/auth-form";
import Home from "@/app/page";
import LibraryPage from "@/app/library/library-page";
import SkillDetailPage from "@/app/library/[skillId]/skill-detail-page";
import NewSkillPage from "@/app/skills/new/page";
import SafetyBlockPanel from "@/components/safety-block-panel";
import AutoDir from "@/components/auto-dir";
import {
  SchemaDrivenForm,
  type JsonSchema,
  type SchemaValidationIssue,
} from "@/components/schema-driven-form";

const skillSchema: JsonSchema = {
  type: "object",
  required: ["name", "platform"],
  properties: {
    name: { type: "string", title: "اسم المهارة" },
    platform: { type: "string", title: "المنصة", enum: ["Claude Code", "Codex"] },
    version: { const: "1.0", title: "الإصدار" },
  },
};

const skillValue = { name: "", platform: "", version: "1.0" };
const sampleSkill = {
  id: "demo",
  title: "مهارة تجريبية",
  category: "تطوير",
  summary: "وصف مختصر للمهارة.",
  platforms: ["Codex"],
  version: "1.0",
  sources: 1,
  updatedAt: "2026-01-01",
};
const validationIssues: SchemaValidationIssue[] = [
  { path: "/name", code: "required", message: "أدخل اسم المهارة", severity: "error" },
];

function contrastRatio(foreground: string, background: string) {
  function luminance(color: string) {
    const channels = color
      .slice(1)
      .match(/.{2}/g)!
      .map((channel) => parseInt(channel, 16) / 255)
      .map((channel) =>
        channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4,
      );
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
  }

  const first = luminance(foreground);
  const second = luminance(background);
  return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
}

function cssVariables(selector: string) {
  const css = readFileSync(resolve(process.cwd(), "app", "globals.css"), "utf8");
  const block = css.match(new RegExp(`${selector}\\s*\\{([^}]+)\\}`))?.[1];
  if (!block) throw new Error(`Could not find CSS token block: ${selector}`);

  return Object.fromEntries(
    Array.from(block.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g), ([, name, value]) => [
      name,
      value,
    ]),
  ) as Record<string, string>;
}

async function expectNoAxeViolations(container: HTMLElement) {
  expect((await axe(container)).violations).toEqual([]);
}

describe("FE-18 accessibility", () => {
  it("supports skip navigation and traps keyboard focus in the mobile navigation dialog", async () => {
    const user = userEvent.setup();
    const { container } = render(<Home />);

    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("link", { name: "انتقل إلى المحتوى الرئيسي" }),
    );

    const menuButton = screen.getByRole("button", { name: "فتح القائمة" });
    await user.click(menuButton);
    expect(screen.getByRole("dialog", { name: "القائمة الرئيسية" })).toHaveAttribute(
      "aria-modal",
      "true",
    );
    await expectNoAxeViolations(container);

    const firstItem = screen.getByRole("link", { name: "SkillForge — الرئيسية" });
    const lastItem = screen.getByRole("link", { name: /تسجيل الدخول/ });
    await waitFor(() => expect(document.activeElement).toBe(firstItem));

    await user.keyboard("{Shift>}{Tab}{/Shift}");
    expect(document.activeElement).toBe(lastItem);
    await user.keyboard("{Tab}");
    expect(document.activeElement).toBe(firstItem);

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() => expect(document.activeElement).toBe(menuButton));
  });

  it("exposes meaningful screen-reader names and announced form errors", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<AuthForm mode="sign-in" />);

    expect(screen.getByRole("textbox", { name: "البريد الإلكتروني" })).toBeInTheDocument();
    expect(screen.getByLabelText("كلمة المرور")).toHaveAttribute("type", "password");
    const toggle = screen.getByRole("button", { name: "إظهار كلمة المرور" });
    toggle.focus();
    await user.keyboard("{Enter}");
    expect(screen.getByLabelText("كلمة المرور")).toHaveAttribute("type", "text");
    expect(screen.getByRole("button", { name: "إخفاء كلمة المرور" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    unmount();

    render(<NewSkillPage />);
    expect(screen.getByRole("textbox", { name: /احكي لنا عن الدور أو المهمة/ })).toHaveAttribute(
      "aria-describedby",
      "skill-description-hint",
    );
    await user.click(screen.getByRole("button", { name: /متابعة/ }));
    expect(screen.getByText("اكتب وصفًا بسيطًا للمهارة عشان نكمل.")).toHaveAttribute(
      "role",
      "alert",
    );
  });

  it("associates schema fields and validation errors with their accessible labels", () => {
    render(
      <SchemaDrivenForm
        schema={skillSchema}
        value={skillValue}
        issues={validationIssues}
        onChange={vi.fn()}
      />,
    );

    expect(screen.getByRole("group", { name: "مواصفات المهارة" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "اسم المهارة" })).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(screen.getByRole("textbox", { name: "اسم المهارة" })).toHaveAccessibleDescription(
      /أدخل اسم المهارة/,
    );
    expect(screen.getByLabelText("الإصدار")).toHaveTextContent("1.0");
    expect(screen.getByRole("combobox", { name: "المنصة" })).toBeInTheDocument();
  });

  it("supports RTL tab keyboard navigation and a single tab stop", async () => {
    const user = userEvent.setup();
    registryMocks.get.mockResolvedValue({
      response: { ok: true, status: 200 },
      data: {
        id: "demo",
        user_id: "user",
        name: "demo-skill",
        description: "Skill summary",
        is_public: true,
        created_at: "2026-01-01T00:00:00Z",
      },
    });
    registryMocks.listVersions.mockResolvedValue({
      response: { ok: true, status: 200 },
      data: [
        {
          id: "version-1",
          skill_id: "demo",
          version_number: 1,
          spec_data: {
            skill: {
              title: "Demo skill",
              summary: "Skill summary",
              domain: "technology/testing",
              kind: "task",
            },
            targets: ["codex"],
            sources: [],
          },
          created_at: "2026-01-01T00:00:00Z",
        },
      ],
    });
    registryMocks.ratingSummary.mockResolvedValue({
      response: { ok: true, status: 200 },
      data: { skill_version_id: "version-1", rating_count: 0, average_score: null },
    });
    const { container } = render(<SkillDetailPage skillId="demo" />);
    const overview = await screen.findByRole("tab", { name: "نظرة عامة" });
    const tabs = screen.getAllByRole("tab");

    expect(tabs.filter((tab) => tab.getAttribute("tabindex") === "0")).toEqual([overview]);
    overview.focus();
    await user.keyboard("{ArrowLeft}");

    const versions = screen.getByRole("tab", { name: "الإصدارات" });
    expect(document.activeElement).toBe(versions);
    expect(versions).toHaveAttribute("aria-selected", "true");
    expect(tabs.filter((tab) => tab.getAttribute("tabindex") === "0")).toEqual([versions]);

    await user.keyboard("{End}");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: "التقييمات" }));
    await user.keyboard("{Home}");
    expect(document.activeElement).toBe(overview);

    await expectNoAxeViolations(container);
  });

  it("has no automated accessibility violations on core navigation and form screens", async () => {
    const home = render(<Home />);
    await expectNoAxeViolations(home.container);
    home.unmount();

    const auth = render(<AuthForm mode="sign-up" />);
    await expectNoAxeViolations(auth.container);
    auth.unmount();

    const createSkill = render(<NewSkillPage />);
    await expectNoAxeViolations(createSkill.container);
    createSkill.unmount();

    const library = render(<LibraryPage />);
    await expectNoAxeViolations(library.container);
    library.unmount();

    const review = render(
      <SchemaDrivenForm
        schema={skillSchema}
        value={skillValue}
        issues={validationIssues}
        onChange={vi.fn()}
      />,
    );
    await expectNoAxeViolations(review.container);
  });

  it("keeps active text and control colors above WCAG AA contrast in both themes", () => {
    const palettes = [cssVariables(":root"), cssVariables(".dark")];
    const requiredPairs = [
      ["foreground", "background"],
      ["text-secondary", "background"],
      ["text-muted", "background"],
      ["accent", "background"],
      ["accent-muted", "background"],
      ["primary-foreground", "primary"],
      ["destructive", "background"],
      ["success", "background"],
    ];

    for (const palette of palettes) {
      for (const [foreground, background] of requiredPairs) {
        expect(
          contrastRatio(palette[foreground], palette[background]),
          `${foreground} on ${background}`,
        ).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("P0-2: the safety block panel is an alert with a named heading and no axe violations", async () => {
    const { container } = render(
      <main dir="rtl">
        <h1>إنشاء مهارة</h1>
        <SafetyBlockPanel
          text={{
            title: "ماقدرناش نكمّل الطلب ده",
            message: "الطلب ممكن يساعد في خداع الناس أو النصب عليهم.",
            helpWith: "نقدر نساعدك تكتشف محاولات النصب وتحمي نفسك وغيرك منها.",
            hint: "اكتب المهارة هتساعد في إيه بشكل أوضح. لو شايف إن ده غلط، تواصل مع الدعم.",
          }}
          actions={<a href="/skills/new">بدء طلب جديد</a>}
        />
      </main>,
    );
    const panel = screen.getByRole("alert", { name: "ماقدرناش نكمّل الطلب ده" });
    expect(panel).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("heading", { level: 2, name: "ماقدرناش نكمّل الطلب ده" })).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("P0-3: AutoDir sets dir=auto and keeps the element and its props", () => {
    render(
      <AutoDir as="h2" className="x" data-testid="q">
        Who is it for?
      </AutoDir>,
    );
    const element = screen.getByTestId("q");
    expect(element.tagName).toBe("H2");
    expect(element).toHaveAttribute("dir", "auto");
    expect(element).toHaveClass("x");
  });
});
