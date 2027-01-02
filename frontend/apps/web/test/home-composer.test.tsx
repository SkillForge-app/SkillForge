// P0-7: the home composer routes to /skills/new with the text in sessionStorage, never the URL.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { router } = vi.hoisted(() => ({ router: { push: vi.fn(), replace: vi.fn() } }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));

import Home from "@/app/page";
import NewSkillPage from "@/app/skills/new/page";
import { draftRequestKey } from "@/lib/skill-session";

const request = "عايز مساعد يراجع عقود السرية ويشرح البنود الخطيرة";

describe("home composer", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
  });

  it("sends the text to /skills/new through sessionStorage, with nothing in the URL", () => {
    render(<Home />);

    fireEvent.change(screen.getByLabelText("اكتب فكرتك"), { target: { value: `  ${request}  ` } });
    fireEvent.click(screen.getByRole("button", { name: "متابعة لإنشاء المهارة" }));

    expect(router.push).toHaveBeenCalledOnce();
    expect(router.push).toHaveBeenCalledWith("/skills/new");
    expect(window.sessionStorage.getItem(draftRequestKey)).toBe(request);
  });

  it("Enter submits too; Shift+Enter does not", () => {
    render(<Home />);
    const prompt = screen.getByLabelText("اكتب فكرتك");
    fireEvent.change(prompt, { target: { value: request } });

    fireEvent.keyDown(prompt, { key: "Enter", shiftKey: true });
    expect(router.push).not.toHaveBeenCalled();
    fireEvent.keyDown(prompt, { key: "Enter" });
    expect(router.push).toHaveBeenCalledWith("/skills/new");
  });

  it("gives no canned reply and has no fake list or dead buttons", () => {
    render(<Home />);

    fireEvent.change(screen.getByLabelText("اكتب فكرتك"), { target: { value: request } });
    fireEvent.click(screen.getByRole("button", { name: "متابعة لإنشاء المهارة" }));

    expect(screen.queryByText(/خلّينا نحوّل فكرتك/)).toBeNull();
    expect(screen.queryByText("أحدث المهارات")).toBeNull();
    expect(screen.queryByText("مهارة مراجعة الكود")).toBeNull();
    expect(screen.queryByRole("button", { name: "حول SkillForge" })).toBeNull();
    expect(screen.queryByRole("button", { name: "إضافة سياق" })).toBeNull();
  });

  it("the suggestions open real pages or start the text", () => {
    render(<Home />);

    expect(screen.getByRole("link", { name: /اكتشاف مهارة/ })).toHaveAttribute("href", "/library");
    expect(screen.getByRole("link", { name: /تحسين مهارة/ })).toHaveAttribute("href", "/my/skills");
    fireEvent.click(screen.getByRole("button", { name: /إنشاء مهارة جديدة/ }));
    expect(screen.getByLabelText("اكتب فكرتك")).toHaveValue("أريد إنشاء مهارة جديدة تساعدني على ");
    expect(router.push).not.toHaveBeenCalled();
  });
});

describe("/skills/new and the composer's draft", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
    window.sessionStorage.setItem("skillforge_access_token", "token");
    window.history.replaceState(null, "", "/skills/new");
  });

  it("pre-fills from sessionStorage once and clears it, so a reload starts empty", async () => {
    window.sessionStorage.setItem(draftRequestKey, request);
    const first = render(<NewSkillPage />);

    await waitFor(() =>
      expect(screen.getByLabelText(/احكي لنا عن الدور أو المهمة/)).toHaveValue(request),
    );
    expect(window.sessionStorage.getItem(draftRequestKey)).toBeNull();

    first.unmount();
    render(<NewSkillPage />);
    await waitFor(() => expect(router.replace).not.toHaveBeenCalled());
    expect(screen.getByLabelText(/احكي لنا عن الدور أو المهمة/)).toHaveValue("");
  });

  it("ignores a ?request= in the URL", async () => {
    window.history.replaceState(null, "", `/skills/new?request=${encodeURIComponent(request)}`);
    render(<NewSkillPage />);

    await waitFor(() => expect(router.replace).not.toHaveBeenCalled());
    expect(screen.getByLabelText(/احكي لنا عن الدور أو المهمة/)).toHaveValue("");
  });
});
