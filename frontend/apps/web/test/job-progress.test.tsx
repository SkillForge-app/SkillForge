import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { getRun, router } = vi.hoisted(() => ({
  getRun: vi.fn(),
  router: { replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => router,
}));

vi.mock("@/lib/api/design-runs", () => ({
  designRunsApi: () => ({ get: getRun }),
}));

import JobProgressPage from "@/app/skills/jobs/[jobId]/progress-page";

const streamControllers: ReadableStreamDefaultController<Uint8Array>[] = [];
const fetchMock = vi.fn<typeof fetch>(async () => {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      streamControllers.push(controller);
    },
  });
  return new Response(body, {
    status: 200,
    headers: { "content-type": "text/event-stream" },
  });
});

function emit(event: string, data: unknown, id?: string) {
  const controller = streamControllers.at(-1);
  if (!controller) throw new Error("No active fetch event stream");
  const frame = `${id === undefined ? "" : `id: ${id}\n`}event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
  act(() => controller.enqueue(new TextEncoder().encode(frame)));
}

function run(status: string, progress: Record<string, unknown>[] = []) {
  return {
    id: "run-123",
    project_id: "project-1",
    status,
    step: status === "running" ? "design" : null,
    progress,
    questions: [],
    user_message: null as string | null,
    error_code: null as string | null,
  };
}

function respondWithRun(snapshot: ReturnType<typeof run>) {
  getRun.mockResolvedValue({
    data: snapshot,
    error: undefined,
    response: { ok: true, status: 200 },
  });
}

describe("FE-10 authenticated Design Run progress stream", () => {
  beforeEach(() => {
    getRun.mockReset();
    router.replace.mockReset();
    fetchMock.mockClear();
    streamControllers.length = 0;
    window.sessionStorage.clear();
    window.sessionStorage.setItem("skillforge_access_token", "test-access-token");
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends the bearer token with the fetch stream and displays progress", async () => {
    respondWithRun(run("running"));
    render(<JobProgressPage jobId="run-123" />);

    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    const [, init] = fetchMock.mock.calls[0]!;
    expect(new Headers(init?.headers).get("authorization")).toBe("Bearer test-access-token");
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/design-runs/run-123/events");

    emit("progress", {
      step: "analyze",
      stage: "started",
      attempt: 1,
      message: "private raw pipeline message is not rendered",
    }, "1");

    expect(await screen.findAllByRole("listitem")).toHaveLength(1);
    expect(screen.queryByText("private raw pipeline message is not rendered")).not.toBeInTheDocument();
  });

  it("orders progress by event ID and ignores replay duplicates", async () => {
    respondWithRun(run("running"));
    render(<JobProgressPage jobId="run-order" />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());

    emit("progress", { step: "design", stage: "done", attempt: 1, message: "done" }, "2");
    emit("progress", { step: "analyze", stage: "started", attempt: 1, message: "started" }, "1");
    emit("progress", { step: "analyze", stage: "started", attempt: 1, message: "started" }, "1");

    const items = await screen.findAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveAttribute("data-step", "analyze");
    expect(items[1]).toHaveAttribute("data-step", "design");
  });

  it("ignores malformed progress events", async () => {
    respondWithRun(run("running"));
    render(<JobProgressPage jobId="run-invalid-event" />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());

    emit("progress", { step: "unknown", message: "ignore" }, "1");

    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });

  it("reconnects with the last event ID and the bearer token", async () => {
    respondWithRun(run("running"));
    render(<JobProgressPage jobId="run-reconnect" />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    emit("progress", { step: "analyze", stage: "started", message: "started" }, "7");
    expect(await screen.findAllByRole("listitem")).toHaveLength(1);

    act(() => streamControllers[0]?.error(new Error("network interrupted")));
    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([, init]) =>
        new Headers(init?.headers).get("last-event-id") === "7",
      )).toBe(true);
    }, { timeout: 3000 });
    await waitFor(() => expect(streamControllers.length).toBeGreaterThan(1));

    const reconnectCall = fetchMock.mock.calls.find(([, init]) =>
      new Headers(init?.headers).get("last-event-id") === "7",
    );
    expect(reconnectCall).toBeDefined();
    const [, reconnectInit] = reconnectCall!;
    const reconnectHeaders = new Headers(reconnectInit?.headers);
    expect(reconnectHeaders.get("last-event-id")).toBe("7");
    expect(reconnectHeaders.get("authorization")).toBe("Bearer test-access-token");
    emit("progress", { step: "design", stage: "attempt", attempt: 2, message: "next" }, "8");
    await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(2));
  });

  it("uses the Design Run response as the final status source", async () => {
    getRun
      .mockResolvedValueOnce({ data: run("running"), error: undefined, response: { ok: true, status: 200 } })
      .mockResolvedValueOnce({ data: run("completed"), error: undefined, response: { ok: true, status: 200 } });
    render(<JobProgressPage jobId="run-done" />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());

    emit("done", run("failed"));

    await waitFor(() => expect(getRun).toHaveBeenCalledTimes(2));
    await waitFor(() => {
      expect(document.querySelector('a[href="/skills/jobs/run-done/result"]')).toBeInTheDocument();
    });
  });

  it("links to the real questions page when the run needs input", async () => {
    getRun.mockResolvedValue({
      data: { ...run("needs_input"), questions: [{ id: "q1", text: "مين الجمهور؟", about: "audience" }] },
      error: undefined,
      response: { ok: true, status: 200 },
    });
    render(<JobProgressPage jobId="run-needs-input" />);

    expect(await screen.findByRole("link", { name: /استكمال الأسئلة/ })).toHaveAttribute(
      "href",
      "/skills/requests/run-needs-input/questions",
    );
  });

  it("shows the Arabic block panel for a blocked run, not its English user_message", async () => {
    respondWithRun({
      ...run("blocked"),
      user_message: "We can't create this skill. It would help deceive or defraud people.",
    });
    render(<JobProgressPage jobId="run-123" />);

    const panel = await screen.findByTestId("safety-block-panel");
    expect(panel).toHaveTextContent("ماقدرناش نكمّل الطلب ده");
    expect(panel).toHaveTextContent("فحص الأمان وقّف الطلب ده");
    expect(screen.queryByText(/defraud/)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "بدء طلب جديد" })).toHaveAttribute("href", "/skills/new");
  });

  it("shows catalogue text for a failed run with a known error_code", async () => {
    respondWithRun({ ...run("failed"), user_message: "The skill budget has been exceeded.", error_code: "budget_exceeded" });
    render(<JobProgressPage jobId="run-123" />);

    expect(await screen.findByText(/وصلت للحد المسموح من التكلفة/)).toBeInTheDocument();
    expect(screen.queryByText(/budget has been exceeded/)).not.toBeInTheDocument();
  });
});

