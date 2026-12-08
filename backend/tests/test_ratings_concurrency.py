from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from backend.tests.database_guard import is_safe_test_database
from fastapi import HTTPException
from sqlalchemy import delete, func, select

from backend.app.db.models import Rating, Skill, SkillVersion, User
from backend.app.db.session import SessionLocal, engine
from backend.app.schemas.ratings import RatingCreate
from backend.app.services.ratings import create_rating
from backend.tests.skillspec_fixtures import load_valid_spec

import json





pytestmark = pytest.mark.skipif(
    not is_safe_test_database(
        engine.url.render_as_string(hide_password=False)
    ),
    reason="Dedicated test database required",
)


def test_concurrent_duplicate_rating():
    owner_id = None
    skill_id = None
    version_id = None

    try:
        with SessionLocal() as db:
            owner = User(
                email=f"{uuid4()}@example.com",
                full_name="Concurrency Test",
                role="user",
            )

            db.add(owner)
            db.flush()
            owner_id = owner.id

            name = f"rating-race-{uuid4().hex[:12]}"

            skill = Skill(
                user_id=owner_id,
                name=name,
                description="Rating concurrency test",
                is_public=True,
            )

            db.add(skill)
            db.flush()
            skill_id = skill.id

            spec = json.loads(
                json.dumps(load_valid_spec(), default=str)
            )

            spec["skill"]["name"] = name

            version = SkillVersion(
                skill_id=skill_id,
                version_number=1,
                spec_data=spec,
            )

            db.add(version)
            db.flush()
            version_id = version.id

            db.commit()

        barrier = Barrier(2, timeout=10)

        def submit(score):
            with SessionLocal() as db:
                barrier.wait()

                try:
                    create_rating(
                        db,
                        skill_id,
                        version_id,
                        owner_id,
                        RatingCreate(score=score),
                    )
                    return 201

                except HTTPException as exc:
                    return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(submit, 5)
            second = pool.submit(submit, 3)

            statuses = sorted([
                first.result(timeout=30),
                second.result(timeout=30),
            ])

        assert statuses == [201, 409], statuses

        with SessionLocal() as db:
            count = db.scalar(
                select(func.count(Rating.id))
                .where(
                    Rating.user_id == owner_id,
                    Rating.skill_version_id == version_id,
                )
            )

            assert count == 1

        print("Concurrent requests:", statuses)
        print("Stored ratings:", count)

    finally:
        if owner_id is not None:
            with SessionLocal() as db:
                if version_id is not None:
                    db.execute(
                        delete(Rating).where(
                            Rating.skill_version_id == version_id
                        )
                    )

                    db.execute(
                        delete(SkillVersion).where(
                            SkillVersion.id == version_id
                        )
                    )

                if skill_id is not None:
                    db.execute(
                        delete(Skill).where(Skill.id == skill_id)
                    )

                db.execute(
                    delete(User).where(User.id == owner_id)
                )

                db.commit()
