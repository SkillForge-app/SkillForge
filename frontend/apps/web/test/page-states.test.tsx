import { fireEvent, render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, it, vi } from "vitest";
import ErrorState from "@/app/error";
import LoadingState from "@/app/loading";
import NotFoundState from "@/app/not-found";
import CookieConsent from "@/components/cookie-consent";

describe("FE-17 route states", () => {
  it("renders an accessible loading state", () => {
    render(<LoadingState />);

    expect(screen.getByRole("main")).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("جاري تحميل الصفحة")).toBeInTheDocument();
  });

  it("allows retrying a route error and exposes an alert", () => {
    const reset = vi.fn();
    render(<ErrorState error={new Error("private detail")} reset={reset} />);

    expect(screen.getByRole("alert")).toHaveTextContent("الصفحة ماقدرتش تكمل التحميل");
    fireEvent.click(screen.getByRole("button", { name: "حاول مرة تانية" }));
    expect(reset).toHaveBeenCalledOnce();
  });

  it("renders a recoverable not-found state", () => {
    render(<NotFoundState />);

    expect(screen.getByRole("heading", { name: "الصفحة مش موجودة" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "العودة للرئيسية" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "استكشف مكتبة المهارات" })).toHaveAttribute(
      "href",
      "/library",
    );
  });

  it("has no automated accessibility violations", async () => {
    const { container, unmount } = render(<LoadingState />);
    expect((await axe(container)).violations).toEqual([]);
    unmount();

    const error = render(<ErrorState error={new Error("private detail")} reset={vi.fn()} />);
    expect((await axe(error.container)).violations).toEqual([]);
    error.unmount();

    const notFound = render(<NotFoundState />);
    expect((await axe(notFound.container)).violations).toEqual([]);
  });

  it("stores and hides the cookie consent choice", async () => {
    window.localStorage.clear();
    render(<CookieConsent />);

    fireEvent.click(await screen.findByRole("button", { name: "موافقة" }));
    expect(window.localStorage.getItem("skillforge-cookie-choice")).toBe("accepted");
    expect(screen.queryByRole("region", { name: "اختيار ملفات الارتباط" })).not.toBeInTheDocument();
  });
});

