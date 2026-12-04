import { act, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { getRun } = vi.hoisted(() => ({ getRun: vi.fn() }));

vi.mock("@/lib/api/design-runs", () => ({
  designRunsApi: () => ({ get: getRun }),
}));

import JobProgressPage from "@/app/skills/jobs/[jobId]/progress-page";

class MockEventSource extends EventTarget {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  static instances: MockEventSource[] = [];
  readyState = MockEventSource.CONNECTING;
  close = vi.fn(() => { this.readyState = MockEventSource.CLOSED; });

  constructor(readonly url: string) {
    super();
    MockEventSource.instances.push(this);
    queueMicrotask(() => this.open());
  }

  open() {
    this.readyState = MockEventSource.OPEN;
    this.dispatchEvent(new Event("open"));
  }

  emit(name: string, data: unknown, lastEventId = "") {
    this.dispatchEvent(new MessageEvent(name, {
      data: JSON.stringify(data),
      lastEventId,
    }));
  }

  disconnect() {
    this.readyState = MockEventSource.CONNECTING;
    this.dispatchEvent(new Event("error"));
  }
}

function run(status: string, progress: Record<string, unknown>[] = []) {
  return {
    id: "run-123",
    project_id: "project-1",
    status,
    step: status === "running" ? "design" : null,
    progress,
    questions: [],
    user_message: null,
    error_code: null,
  };
}

function respondWithRun(snapshot: ReturnType<typeof run>) {
  getRun.mockResolvedValue({
    data: snapshot,
    error: undefined,
    response: { ok: true, status: 200 },
  });
}

describe("FE-10 live Design Run progress", () => {
  beforeEach(() => {
    getRun.mockReset();
    MockEventSource.instances = [];
    vi.stubGlobal("EventSource", MockEventSource);
  });

  it("connects through the same-origin backend rewrite and displays the pipeline state", async () => {
    respondWithRun(run("running"));
    render(<JobProgressPage jobId="run-123" />);

    const liveUpdates = await screen.findByText(/التحديثات المباشرة متصلة/);
    expect(liveUpdates).toBeInTheDocument();
    expect(MockEventSource.instances[0]?.url).toBe("/backend/api/v1/design-runs/run-123/events");

    act(() => MockEventSource.instances[0]?.emit("progress", {
      step: "analyze",
      stage: "started",
      attempt: 1,
      message: "private raw pipeline message is not rendered",
    }, "1"));

    expect(await screen.findByText("فهم الطلب — بدأت المرحلة (1)")).toBeInTheDocument();
    expect(screen.queryByText("private raw pipeline message is not rendered")).not.toBeInTheDocument();
  });

  it("orders out-of-order events by their SSE IDs and ignores replay duplicates", async () => {
    respondWithRun(run("running"));
    render(<JobProgressPage jobId="run-order" />);
    await screen.findByText(/التحديثات المباشرة متصلة/);
    const stream = MockEventSource.instances[0]!;

    act(() => {
      stream.emit("progress", { step: "design", stage: "done", attempt: 1 }, "2");
      stream.emit("progress", { step: "analyze", stage: "started", attempt: 1 }, "1");
      stream.emit("progress", { step: "analyze", stage: "started", attempt: 1 }, "1");
    });

    const items = await screen.findAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("فهم الطلب");
    expect(items[1]).toHaveTextContent("تصميم المهارة");
  });

  it("leaves EventSource open on a network interruption so native Last-Event-ID reconnect can run", async () => {
    respondWithRun(run("running"));
    render(<JobProgressPage jobId="run-reconnect" />);
    await screen.findByText(/التحديثات المباشرة متصلة/);
    const stream = MockEventSource.instances[0]!;

    act(() => stream.disconnect());

    expect(await screen.findByText(/بنحاول نرجع تلقائيًا/)).toBeInTheDocument();
    expect(stream.close).not.toHaveBeenCalled();

    act(() => {
      stream.open();
      stream.emit("progress", { step: "analyze", stage: "started" }, "1");
    });
    expect(await screen.findByText("فهم الطلب — بدأت المرحلة")).toBeInTheDocument();
  });

  it("uses the Design Run response as the final status source when the stream completes", async () => {
    getRun
      .mockResolvedValueOnce({ data: run("running"), error: undefined, response: { ok: true, status: 200 } })
      .mockResolvedValueOnce({ data: run("completed"), error: undefined, response: { ok: true, status: 200 } });
    render(<JobProgressPage jobId="run-done" />);
    await screen.findByText(/التحديثات المباشرة متصلة/);

    act(() => MockEventSource.instances[0]?.emit("done", run("failed")));

    expect(await screen.findByRole("link", { name: /عرض النتيجة/ })).toHaveAttribute(
      "href",
      "/skills/jobs/run-done/result",
    );
    await waitFor(() => expect(MockEventSource.instances[0]?.close).toHaveBeenCalled());
  });
});
