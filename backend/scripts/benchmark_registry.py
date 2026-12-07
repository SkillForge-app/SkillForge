import asyncio
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path.cwd()))
sys.path.append(os.environ["BACKEND_SITE_PACKAGES"])

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from core.analysis.gap_checker import (
    load_settings,
    request_text,
    skill_text,
)
from core.llm import embed, load_config
from evaluation.gap.data import (
    load_fixture_cards,
    load_pairs,
)

from backend.app.db.models import Skill, SkillVersion, User
from backend.app.db.session import engine
from backend.app.services.registry_embeddings import (
    save_embedding,
    semantic_search,
)
from backend.tests.skillspec_fixtures import load_valid_spec


def main():
    assert engine.url.database == "skillforge_be11_test"

    cards = [
        card for card in load_fixture_cards()
        if card.source == "registry"
    ]

    dataset = load_pairs("test")
    available = {card.id for card in cards}

    test_requests = [
        request for request in dataset.requests
        if available.intersection(request.match)
    ]

    dev_dataset = load_pairs("dev")

    dev_requests = [
        request for request in dev_dataset.requests
        if available.intersection(request.match)
    ]

    requests = (test_requests + dev_requests)[:20]

    print("Available test queries:", len(test_requests))
    print("Available dev queries:", len(dev_requests))
    print("Selected queries:", len(requests))

    assert len(requests) == 20

    settings = load_settings()
    role = load_config().role("embedding")

    assert role.model == "local/BAAI/bge-small-en-v1.5"
    assert role.dimensions == 384

    print("Dataset:", dataset.version)
    print("Registry cards:", len(cards))
    print("Test queries:", len(requests))
    print("Model:", role.model)

    prefix = role.query_prefix if settings.query_prefix else ""

    queries = [
        prefix + request_text(
            request.analyzed(), settings.request_text
        )
        for request in requests
    ]

    async def generate_vectors():
        card_vectors = await embed(
            [skill_text(card) for card in cards]
        )
        query_vectors = await embed(queries)
        return card_vectors, query_vectors

    card_vectors, query_vectors = asyncio.run(
        generate_vectors()
    )

    results = []

    with engine.connect() as connection:
        transaction = connection.begin()
        db = Session(bind=connection)

        try:
            existing = db.scalar(
                select(func.count())
                .select_from(Skill)
                .where(Skill.is_public.is_(True))
            )

            assert existing == 0, (
                "Benchmark requires an empty public test registry"
            )

            owner = User(
                email=f"benchmark-{uuid4()}@example.com",
                full_name="Benchmark User",
                role="user",
            )

            db.add(owner)
            db.flush()

            for card, vector in zip(
                cards, card_vectors, strict=True
            ):
                skill = Skill(
                    user_id=owner.id,
                    name=card.name,
                    description=card.description,
                    is_public=True,
                )

                db.add(skill)
                db.flush()

                spec = json.loads(
                    json.dumps(load_valid_spec(), default=str)
                )

                spec["skill"].update({
                    "name": card.name,
                    "title": card.title,
                    "summary": card.description,
                    "kind": card.kind,
                    "domain": card.domain,
                })

                spec["triggers"]["use_when"] = card.use_when

                version = SkillVersion(
                    skill_id=skill.id,
                    version_number=1,
                    spec_data=spec,
                )

                db.add(version)
                db.flush()

                save_embedding(
                    db, skill.id, version.id, vector
                )

            for request, vector in zip(
                requests, query_vectors, strict=True
            ):
                ranked = semantic_search(
                    db, vector, limit=5
                )

                ids = [
                    f"registry:{skill.name}"
                    for skill in ranked
                ]

                expected = set(request.match) & available

                hit1 = bool(ids and ids[0] in expected)
                hit5 = bool(expected.intersection(ids))

                result = {
                    "query_id": request.id,
                    "split": "test" if request.id.startswith("gt-") else "dev",
                    "query": request.text,
                    "expected": sorted(expected),
                    "retrieved": ids,
                    "hit_at_1": hit1,
                    "hit_at_5": hit5,
                }

                results.append(result)

                print(
                    request.id,
                    "PASS" if hit5 else "FAIL",
                    "Top result:",
                    ids[0] if ids else "None",
                )

        finally:
            db.close()
            transaction.rollback()

    hits1 = sum(item["hit_at_1"] for item in results)
    hits5 = sum(item["hit_at_5"] for item in results)

    report = {
        "model": role.model,
        "dimensions": role.dimensions,
        "dataset": {"test": dataset.version, "dev": dev_dataset.version},
        "query_count": len(results),
        "registry_cards": len(cards),
        "hit_at_1": hits1 / len(results),
        "hit_at_5": hits5 / len(results),
        "results": results,
    }

    output = Path("backend/docs/be11-benchmark.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("\n===== BE-11 BENCHMARK RESULTS =====")
    print(f"Hit@1: {hits1}/20 ({hits1 / 20:.0%})")
    print(f"Hit@5: {hits5}/20 ({hits5 / 20:.0%})")
    print("Report:", output)
    print("Benchmark data rolled back")


if __name__ == "__main__":
    main()
