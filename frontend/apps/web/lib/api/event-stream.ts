export type ServerSentEvent = {
  event: string;
  id: string;
  data: string;
};

export type EventStreamConnectionState = "connecting" | "connected" | "reconnecting";

type EventStreamOptions = {
  signal: AbortSignal;
  getToken: () => string | null;
  onEvent: (event: ServerSentEvent) => boolean | void;
  onConnectionState?: (state: EventStreamConnectionState) => void;
  onHttpError?: (status: number) => void;
  retryDelayMs?: number;
};

function waitForRetry(delayMs: number, signal: AbortSignal) {
  return new Promise<void>((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }

    const timer = window.setTimeout(finish, delayMs);
    function finish() {
      window.clearTimeout(timer);
      signal.removeEventListener("abort", finish);
      resolve();
    }
    signal.addEventListener("abort", finish, { once: true });
  });
}

export async function consumeEventStream(url: string, options: EventStreamOptions) {
  const { signal, getToken, onEvent, onConnectionState, onHttpError } = options;
  const retryDelayMs = options.retryDelayMs ?? 500;
  let lastEventId = "";
  let retryDelay = retryDelayMs;

  while (!signal.aborted) {
    onConnectionState?.(lastEventId ? "reconnecting" : "connecting");

    try {
      const headers = new Headers({ Accept: "text/event-stream" });
      const token = getToken();
      if (token) headers.set("Authorization", `Bearer ${token}`);
      if (lastEventId) headers.set("Last-Event-ID", lastEventId);

      const response = await fetch(url, {
        method: "GET",
        headers,
        signal,
        cache: "no-store",
      });

      if (!response.ok) {
        if ([400, 401, 403, 404].includes(response.status)) {
          onHttpError?.(response.status);
          return;
        }
        throw new Error(`Event stream returned ${response.status}`);
      }
      if (!response.body) throw new Error("Event stream response has no body");

      onConnectionState?.("connected");
      retryDelay = retryDelayMs;
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let eventName = "message";
      let dataLines: string[] = [];
      let eventId = lastEventId;
      let stopped = false;

      const dispatch = () => {
        if (dataLines.length) {
          const shouldStop = onEvent({ event: eventName, id: eventId, data: dataLines.join("\n") });
          if (shouldStop) stopped = true;
        }
        lastEventId = eventId;
        eventName = "message";
        dataLines = [];
      };

      const processLine = (line: string) => {
        if (line === "") {
          dispatch();
          return;
        }
        if (line.startsWith(":")) return;

        const separator = line.indexOf(":");
        const field = separator < 0 ? line : line.slice(0, separator);
        const value = separator < 0 ? "" : line.slice(separator + 1).replace(/^ /, "");
        if (field === "event") eventName = value;
        else if (field === "data") dataLines.push(value);
        else if (field === "id" && !value.includes("\0")) eventId = value;
      };

      try {
        while (!signal.aborted && !stopped) {
          const { done, value } = await reader.read();
          if (done) {
            buffer += decoder.decode();
            if (buffer) processLine(buffer.replace(/\r$/, ""));
            if (dataLines.length) dispatch();
            break;
          }

          buffer += decoder.decode(value, { stream: true });
          let lineEnd = buffer.indexOf("\n");
          while (lineEnd >= 0 && !stopped) {
            processLine(buffer.slice(0, lineEnd).replace(/\r$/, ""));
            buffer = buffer.slice(lineEnd + 1);
            lineEnd = buffer.indexOf("\n");
          }
        }
      } finally {
        if (signal.aborted || stopped) void reader.cancel().catch(() => undefined);
        reader.releaseLock();
      }

      if (stopped || signal.aborted) return;
    } catch {
      if (signal.aborted) return;
    }

    if (signal.aborted) return;
    onConnectionState?.("reconnecting");
    await waitForRetry(retryDelay, signal);
    retryDelay = Math.min(retryDelay * 2, 5_000);
  }
}

