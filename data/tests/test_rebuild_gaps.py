"""Known gaps of the DE-05 pipeline when the extraction fingerprint changes (AI's EXTRACTION_VERSION, for example PR #40).

Design of the fix: docs/proposals/de-rebuild-after-extraction-change.md. The tests state the wanted behaviour and are expected
to fail today. They are strict: when a fix makes one pass, pytest fails until its `xfail` mark is removed.
"""
from datetime import timedelta

import pytest
from fakes import T0, FakeExtract, fake_config, page_bytes
from test_pipeline import A, B, Env

NEWER = fake_config(version="2")          # the same pipeline after AI changed what a config produces


@pytest.fixture
def env(db):
    return Env(db)


@pytest.mark.xfail(
    strict=True, raises=AssertionError,
    reason="a changed page processed under a config that is not active loses its old chunks and shows none: it leaves search",
)
def test_a_changed_page_stays_visible_while_the_new_config_is_not_active(env):
    env.run(A)
    assert len(env.chunk_ids()) == 3

    env.run(B, config=NEWER, at=T0 + timedelta(days=1))          # the content changed before active_config was switched

    assert env.chunk_ids() != [], "the page must still be in knowledge_chunks (old content or new)"


@pytest.mark.xfail(
    strict=True, raises=AssertionError,
    reason="_find_document ignores chunk_config_hash for a rejected page: the same content counts as unchanged and is not screened again",
)
def test_a_rejected_page_is_screened_again_under_a_new_config(env):
    hostile = page_bytes(("an api doc sentence the old rules rejected",), title="API docs", reject=("injection",))
    assert env.run(hostile).status == "rejected"
    newer_rules = FakeExtract()
    env.extract = newer_rules                                     # the new AI code, same bytes as before

    env.run(hostile, config=NEWER, at=T0 + timedelta(days=1))

    assert newer_rules.calls == 1, "the new extraction code never saw the page"
