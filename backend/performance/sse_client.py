import json
import time

import gevent
from requests.exceptions import RequestException


def read_progress_stream(
    client,
    run_id,
    cursor=0,
    disconnect_after_first=False,
    timeout=120,
):
    started = time.monotonic()
    deadline = started + timeout
    received = []
    snapshot = None
    disconnected = False
    error = None

    headers = {
        "Accept": "text/event-stream",
        "Last-Event-ID": str(cursor),
    }

    with client.get(
        f"/api/v1/design-runs/{run_id}/events",
        name="Design / SSE Stream",
        headers=headers,
        stream=True,
        timeout=(10, 30),
        allow_redirects=False,
        catch_response=True,
    ) as response:
        try:
            if response.status_code != 200:
                raise RuntimeError(
                    f"SSE HTTP status: {response.status_code}"
                )

            if not response.headers.get(
                "Content-Type", ""
            ).startswith("text/event-stream"):
                raise RuntimeError("Invalid SSE content type")

            if response.headers.get("X-Accel-Buffering") != "no":
                raise RuntimeError("SSE buffering not disabled")

            response.encoding = "utf-8"
            fields = {}

            with gevent.Timeout(
                max(0.001, deadline - time.monotonic()),
                RuntimeError("SSE deadline exceeded"),
            ):
                for line in response.iter_lines(
                    chunk_size=1,
                    decode_unicode=True,
                ):
                    if time.monotonic() >= deadline:
                        raise RuntimeError("SSE deadline exceeded")

                    if line.startswith(":"):
                        continue

                    if line:
                        key, separator, value = line.partition(":")

                        if separator:
                            value = value.removeprefix(" ")

                            if key == "data" and key in fields:
                                fields[key] += "\n" + value
                            else:
                                fields[key] = value

                        continue

                    if not fields:
                        continue

                    event = fields.get("event", "message")
                    payload = json.loads(fields.get("data", "{}"))

                    if not isinstance(payload, dict):
                        raise RuntimeError("Invalid SSE payload")

                    if event == "progress":
                        event_id = int(fields["id"])

                        if event_id != cursor + 1:
                            raise RuntimeError(
                                "Missing or duplicated progress event"
                            )

                        cursor = event_id
                        received.append(payload)

                        if disconnect_after_first:
                            disconnected = True
                            break

                    elif event == "done":
                        snapshot = payload
                        break

                    elif event == "run_error":
                        raise RuntimeError("SSE run error")

                    elif event == "reset":
                        raise RuntimeError("Unexpected cursor reset")

                    fields = {}

            if not disconnected and snapshot is None:
                raise RuntimeError("SSE ended without done event")

        except RequestException as exc:
            error = f"SSE transport failure: {type(exc).__name__}"

        except (RuntimeError, ValueError, KeyError) as exc:
            error = str(exc)

        finally:
            response.close()

        if error:
            response.failure(error)
        else:
            response.success()

    if error:
        raise RuntimeError(error)

    return cursor, received, snapshot, disconnected
