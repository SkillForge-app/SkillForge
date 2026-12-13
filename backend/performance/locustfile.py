import io
import os
import zipfile
import time
from uuid import uuid4

import gevent
from locust import HttpUser, between, events, task
from locust.exception import StopUser

from backend.performance.sse_client import read_progress_stream


_test_stopping = False


@events.test_start.add_listener
def reset_shutdown_state(environment, **kwargs):
    global _test_stopping
    _test_stopping = False


@events.test_stopping.add_listener
def begin_shutdown(environment, **kwargs):
    global _test_stopping
    _test_stopping = True


class GenerationUser(HttpUser):
    wait_time = between(1, 3)

    def reject_unsafe_start(self, reason):
        self.environment.process_exit_code = 1

        self.environment.events.request.fire(
            request_type="SAFETY",
            name="Load Test / Startup",
            response_time=0,
            response_length=0,
            exception=RuntimeError(reason),
            context={},
        )

        raise StopUser()

    def on_start(self):
        self.client.trust_env = False

        if os.getenv("SKILLFORGE_LOAD_TEST") != "1":
            self.reject_unsafe_start("Unsafe load test configuration")

        allowed_host = os.getenv(
            "SKILLFORGE_LOAD_TEST_HOST",
            "http://127.0.0.1:8019",
        )

        if (
            self.host.rstrip("/") != "http://127.0.0.1:8019"
            or allowed_host.rstrip("/") != "http://127.0.0.1:8019"
        ):
            self.reject_unsafe_start("Unsafe load test configuration")

        try:
            response = self.client.get(
                "/internal/load-test-safety",
                name="Safety / Fake AI",
                timeout=5,
                allow_redirects=False,
            )

            if response.status_code != 200:
                self.reject_unsafe_start("Unsafe load test configuration")

            if response.json() != {
                "load_test": True,
                "fake_ai": True,
            }:
                self.reject_unsafe_start("Unsafe load test configuration")

        except (ValueError, OSError):
            self.reject_unsafe_start("Safety preflight failed")

        self.client.headers.update(
            {"X-SkillForge-Load-Test": "1"}
        )

        email = f"load-{uuid4().hex}@example.com"
        password = f"LoadTest-{uuid4().hex}!"

        self.request_json(
            "POST",
            "/api/v1/auth/register",
            "Auth / Register",
            {
                "email": email,
                "password": password,
                "full_name": "Performance Test User",
            },
        )

        auth = self.request_json(
            "POST",
            "/api/v1/auth/login",
            "Auth / Login",
            {
                "email": email,
                "password": password,
            },
        )

        token = auth["token"]["access_token"]

        self.client.headers.update(
            {"Authorization": f"Bearer {token}"}
        )

    def request_json(self, method, path, name, payload=None):
        expected = {
            "Auth / Register": 201,
            "Auth / Login": 200,
            "Project / Create": 201,
            "Design / Create": 202,
            "Design / Answers": 202,
            "Design / Status": 200,
            "Compilation / Create": 201,
            "Compilation / Status": 200,
        }

        error = None
        data = None

        with self.client.request(
            method,
            path,
            name=name,
            json=payload,
            timeout=30,
            allow_redirects=False,
            catch_response=True,
        ) as response:
            if response.status_code == 0:
                transport_error = getattr(response, "error", None)
                error = (
                    "Transport failure: "
                    f"{type(transport_error).__name__}"
                )
            elif response.status_code != expected[name]:
                error = f"Unexpected HTTP status: {response.status_code}"
            else:
                try:
                    data = response.json()
                    if not isinstance(data, dict):
                        raise ValueError("Expected JSON object")
                except ValueError:
                    error = "Invalid JSON response"

            if error:
                response.failure(error)
            else:
                response.success()

        if error:
            raise RuntimeError(error)

        return data

    def record_flow(self, name, started, error=None):
        self.environment.events.request.fire(
            request_type="FLOW",
            name=name,
            response_time=(time.monotonic() - started) * 1000,
            response_length=0,
            exception=RuntimeError(error) if error else None,
            context={},
        )

    def wait_for_design(self, run_id):
        deadline = time.monotonic() + 120
        answered = False

        while time.monotonic() < deadline:
            data = self.request_json(
                "GET",
                f"/api/v1/design-runs/{run_id}",
                "Design / Status",
            )

            status = data["status"]

            if status == "completed":
                if not data.get("spec_version_id"):
                    raise RuntimeError("Missing spec version")
                return data

            if status == "needs_input":
                if answered:
                    raise RuntimeError("Repeated clarification")

                answers = [
                    {
                        "question_id": question["id"],
                        "text": "AI engineers using Codex",
                    }
                    for question in data["questions"]
                ]

                self.request_json(
                    "POST",
                    f"/api/v1/design-runs/{run_id}/answers",
                    "Design / Answers",
                    {"answers": answers},
                )

                answered = True

            elif status in {"failed", "blocked", "retry_later"}:
                raise RuntimeError(f"Design ended with {status}")

            gevent.sleep(1)

        raise RuntimeError("Design completion timeout")

    def wait_for_design_sse(self, run_id):
        started = time.monotonic()
        deadline = started + 120
        cursor = 0
        received = []
        answered = False
        reconnect_tested = False
        error = "SSE flow interrupted"

        try:
            while time.monotonic() < deadline:
                cursor, batch, snapshot, disconnected = (
                    read_progress_stream(
                        self.client,
                        run_id,
                        cursor=cursor,
                        disconnect_after_first=not reconnect_tested,
                        timeout=deadline - time.monotonic(),
                    )
                )

                received.extend(batch)

                if disconnected:
                    reconnect_tested = True
                    continue

                if snapshot is None:
                    raise RuntimeError("Missing SSE snapshot")

                if snapshot.get("progress") != received:
                    raise RuntimeError(
                        "SSE progress differs from final snapshot"
                    )

                status = snapshot["status"]

                if status == "completed":
                    if not snapshot.get("spec_version_id"):
                        raise RuntimeError("Missing spec version")

                    if not reconnect_tested:
                        raise RuntimeError(
                            "SSE reconnect was not exercised"
                        )

                    error = None
                    return snapshot

                if status == "needs_input":
                    if answered:
                        raise RuntimeError("Repeated clarification")

                    answers = [
                        {
                            "question_id": question["id"],
                            "text": "AI engineers using Codex",
                        }
                        for question in snapshot["questions"]
                    ]

                    self.request_json(
                        "POST",
                        f"/api/v1/design-runs/{run_id}/answers",
                        "Design / Answers",
                        {"answers": answers},
                    )

                    answered = True
                    continue

                raise RuntimeError(f"Design ended with {status}")

            raise RuntimeError("SSE completion timeout")

        except (RuntimeError, KeyError) as exc:
            error = str(exc)
            raise

        finally:
            self.record_flow(
                "Design / SSE Completion",
                started,
                error,
            )

    def wait_for_compilation(self, run_id):
        deadline = time.monotonic() + 120

        while time.monotonic() < deadline:
            data = self.request_json(
                "GET",
                f"/api/v1/runs/{run_id}",
                "Compilation / Status",
            )

            if data["status"] == "completed":
                return

            if data["status"] == "failed":
                raise RuntimeError("Compilation failed")

            gevent.sleep(1)

        raise RuntimeError("Compilation completion timeout")

    @task
    def generate_skill(self):
        if _test_stopping:
            raise StopUser()

        started = time.monotonic()
        error = "Generation interrupted"

        try:
            project = self.request_json(
                "POST",
                "/api/v1/projects",
                "Project / Create",
                {
                    "name": f"Load Test {uuid4().hex}",
                    "description": "Synthetic performance test",
                },
            )

            project_id = project["id"]
            design_started = time.monotonic()

            try:
                run = self.request_json(
                    "POST",
                    "/api/v1/design-runs",
                    "Design / Create",
                    {
                        "project_id": project_id,
                        "request": (
                            'We are a 6-person startup building a support chatbot on top of an LLM. I '
                            'want a skill that acts like a senior AI engineer for Codex: it should help '
                            'us pick models and embeddings, design retrieval over our help-centre '
                            'articles, write evaluation sets, and warn us about cost and prompt-injection '
                            'risks before we ship.'
                        ),
                        "targets": ["codex"],
                    },
                )

                mode = os.getenv(
                    "SKILLFORGE_LOAD_MODE", "polling"
                )

                if mode == "sse":
                    design = self.wait_for_design_sse(run["id"])
                elif mode == "polling":
                    design = self.wait_for_design(run["id"])
                else:
                    raise RuntimeError("Invalid load test mode")

            except (RuntimeError, StopUser, KeyError):
                self.record_flow(
                    "Design / Completion",
                    design_started,
                    "Design unsuccessful",
                )
                raise

            self.record_flow(
                "Design / Completion",
                design_started,
            )

            compilation_started = time.monotonic()

            try:
                compilation = self.request_json(
                    "POST",
                    "/api/v1/runs",
                    "Compilation / Create",
                    {
                        "project_id": project_id,
                        "spec_version_id": design["spec_version_id"],
                        "target_platform": "codex",
                    },
                )

                self.wait_for_compilation(compilation["id"])

            except (RuntimeError, StopUser, KeyError):
                self.record_flow(
                    "Compilation / Completion",
                    compilation_started,
                    "Compilation unsuccessful",
                )
                raise

            self.record_flow(
                "Compilation / Completion",
                compilation_started,
            )

            download_error = None

            with self.client.get(
                f"/api/v1/runs/{compilation['id']}/download",
                name="Compilation / Download",
                timeout=30,
                allow_redirects=False,
                catch_response=True,
            ) as response:
                if response.status_code == 0:
                    transport_error = getattr(response, "error", None)
                    download_error = (
                        "Download transport failure: "
                        f"{type(transport_error).__name__}"
                    )
                elif response.status_code != 200:
                    download_error = (
                        f"Download HTTP status: {response.status_code}"
                    )
                else:
                    try:
                        with zipfile.ZipFile(
                            io.BytesIO(response.content)
                        ) as archive:
                            names = archive.namelist()

                            if "AGENTS.md" not in names:
                                raise ValueError("Missing AGENTS.md")

                            if archive.testzip() is not None:
                                raise ValueError("Corrupted ZIP")

                    except (zipfile.BadZipFile, ValueError):
                        download_error = "Invalid skill package"

                if download_error:
                    response.failure(download_error)
                else:
                    response.success()

            if download_error:
                raise RuntimeError(download_error)

            error = None

        except StopUser:
            error = "HTTP request failed"
            raise

        except (RuntimeError, KeyError) as exc:
            error = str(exc)

        finally:
            self.record_flow(
                "Generation / End-to-End",
                started,
                error,
            )
