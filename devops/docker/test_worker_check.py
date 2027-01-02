"""worker_check.py --require-knowledge, with stand-ins for AI's store and config: no database, no
model, no ai/ package (plain python3, as CI's lint job runs it).

    python3 -m unittest discover -s devops/docker -p 'test_*.py' -v
"""

import contextlib
import importlib.util
import io
import os
import sys
import types
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
DSN = "postgresql://skillforge_ai_reader:not-a-real-password@postgres:5432/skillforge"


def load_worker_check() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("worker_check", HERE / "worker_check.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class StoreInfo:
    count: int
    model: str | None
    dimensions: int | None


def check_model(info: StoreInfo, model: str, dimensions: int) -> None:  # as AI's
    if info.count and (info.model != model or info.dimensions != dimensions):
        raise ConfigError(f"the index holds {info.dimensions}-dimension vectors from {info.model}")


class FakeStore:
    def __init__(self, info: StoreInfo | None = None, error: Exception | None = None):
        self._info, self._error = info, error

    def info(self) -> StoreInfo:
        if self._error is not None:
            raise self._error
        assert self._info is not None
        return self._info


def fake_ai(store: FakeStore | Exception) -> dict[str, types.ModuleType]:
    """core.knowledge.store and core.llm, as far as the knowledge check uses them."""
    store_module = types.ModuleType("core.knowledge.store")
    store_module.check_model = check_model  # type: ignore[attr-defined]

    def store_from_env() -> FakeStore:
        if isinstance(store, Exception):
            raise store
        return store

    store_module.store_from_env = store_from_env  # type: ignore[attr-defined]
    llm = types.ModuleType("core.llm")
    llm.ConfigError = ConfigError  # type: ignore[attr-defined]
    role = types.SimpleNamespace(model="local/BAAI/bge-small-en-v1.5", dimensions=384)
    llm.load_config = lambda: types.SimpleNamespace(role=lambda name: role)  # type: ignore[attr-defined]
    return {
        "core": types.ModuleType("core"),
        "core.knowledge": types.ModuleType("core.knowledge"),
        "core.knowledge.store": store_module,
        "core.llm": llm,
    }


REAL = {
    "SKILLFORGE_PIPELINE": "real",
    "SKILLFORGE_VECTOR_STORE": "pgvector",
    "SKILLFORGE_PGVECTOR_DSN": DSN,
    "SKILLFORGE_PGVECTOR_TABLE": "knowledge.knowledge_chunks",
}


class RequireKnowledge(unittest.TestCase):
    def run_check(self, store: FakeStore | Exception, **env: str) -> tuple[int, str]:
        environ = {k: v for k, v in os.environ.items() if not k.startswith("SKILLFORGE_")}
        environ.update(REAL)
        environ.update(env)
        out = io.StringIO()
        with (
            mock.patch.dict(os.environ, environ, clear=True),
            mock.patch.dict(sys.modules, fake_ai(store)),
            mock.patch.object(sys, "argv", ["worker_check.py", "--require-knowledge"]),
            contextlib.redirect_stdout(out),
        ):
            code = load_worker_check().main()
        return code, out.getvalue()

    def test_chunks_of_the_pinned_model_pass(self) -> None:
        code, out = self.run_check(FakeStore(StoreInfo(71, "local/BAAI/bge-small-en-v1.5", 384)))
        self.assertEqual(code, 0)
        self.assertIn("knowledge ok (knowledge.knowledge_chunks: 71 chunks", out)

    def test_an_empty_knowledge_base_fails_in_real_mode_and_says_how_to_fill_it(self) -> None:
        code, out = self.run_check(FakeStore(StoreInfo(0, None, None)))
        self.assertEqual(code, 1)
        self.assertIn("knowledge base EMPTY", out)
        self.assertIn("skillforge_data.seed_knowledge --apply --if-empty", out)

    def test_an_empty_pipeline_setting_is_real_mode(self) -> None:
        # Backend's get_pipeline() runs the real pipeline unless SKILLFORGE_PIPELINE says fake.
        code, _ = self.run_check(FakeStore(StoreInfo(0, None, None)), SKILLFORGE_PIPELINE="")
        self.assertEqual(code, 1)

    def test_vectors_of_another_model_fail(self) -> None:
        code, out = self.run_check(FakeStore(StoreInfo(20, "local/other-model", 768)))
        self.assertEqual(code, 1)
        self.assertIn("does not match the embedding model", out)

    def test_a_database_error_fails_without_printing_the_connection_string(self) -> None:
        error = RuntimeError(f'connection to server failed: password authentication failed ({DSN})')
        code, out = self.run_check(FakeStore(error=error))
        self.assertEqual(code, 1)
        self.assertIn("knowledge base not readable (RuntimeError)", out)
        self.assertNotIn("not-a-real-password", out)
        self.assertNotIn("postgres:5432", out)

    def test_a_store_setting_error_fails(self) -> None:
        code, out = self.run_check(ConfigError("SKILLFORGE_VECTOR_STORE=pgvector needs SKILLFORGE_PGVECTOR_DSN"))
        self.assertEqual(code, 1)
        self.assertIn("not readable: SKILLFORGE_VECTOR_STORE=pgvector needs", out)

    def test_fake_mode_needs_no_knowledge_base(self) -> None:
        for name in ("SKILLFORGE_PIPELINE", "SKILLFORGE_RETRIEVER"):
            with self.subTest(name=name):
                code, out = self.run_check(RuntimeError("never read"), **{name: "fake"})
                self.assertEqual(code, 0)
                self.assertIn(f"not needed ({name}=fake)", out)


if __name__ == "__main__":
    unittest.main()
