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
    expect(screen.getByText("Ø¬Ø§Ø±ÙŠ ØªØ­Ù…ÙŠÙ„ Ø§Ù„ØµÙØ­Ø©")).toBeInTheDocument();
  });

  it("allows retrying a route error and exposes an alert", () => {
    const reset = vi.fn();
    render(<ErrorState error={new Error("private detail")} reset={reset} />);

    expect(screen.getByRole("alert")).toHaveTextContent("Ø§Ù„ØµÙØ­Ø© Ù…Ø§Ù‚Ø¯Ø±ØªØ´ ØªÙƒÙ…Ù„ Ø§Ù„ØªØ­Ù…ÙŠÙ„");
    fireEvent.click(screen.getByRole("button", { name: "Ø­Ø§ÙˆÙ„ Ù…Ø±Ø© ØªØ§Ù†ÙŠØ©" }));
    expect(reset).toHaveBeenCalledOnce();
  });

  it("renders a recoverable not-found state", () => {
    render(<NotFoundState />);

    expect(screen.getByRole("heading", { name: "Ø§Ù„ØµÙØ­Ø© Ù…Ø´ Ù…ÙˆØ¬ÙˆØ¯Ø©" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ø§Ù„Ø¹ÙˆØ¯Ø© Ù„Ù„Ø±Ø¦ÙŠØ³ÙŠØ©" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "Ø§Ø³ØªÙƒØ´Ù Ù…ÙƒØªØ¨Ø© Ø§Ù„Ù…Ù‡Ø§Ø±Ø§Øª" })).toHaveAttribute(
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

    fireEvent.click(await screen.findByRole("button", { name: "Ù…ÙˆØ§ÙÙ‚Ø©" }));
    expect(window.localStorage.getItem("skillforge-cookie-choice")).toBe("accepted");
    expect(screen.queryByRole("region", { name: "Ø§Ø®ØªÙŠØ§Ø± Ù…Ù„ÙØ§Øª Ø§Ù„Ø§Ø±ØªØ¨Ø§Ø·" })).not.toBeInTheDocument();
  });
});

