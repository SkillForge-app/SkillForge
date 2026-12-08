"""BE-15: Create a SkillSpec using the shared AI pipeline."""

import asyncio
import json
from pathlib import Path
from uuid import uuid4

from backend.app.pipeline.core_adapter import get_pipeline
from backend.app.pipeline.runner import RunState, start, answer


async def create_spec(
    request: str,
    platform: str,
) -> dict:

    request = request.strip()

    if not 1 <= len(request) <= 4000:
        raise ValueError(
            "Request must contain 1 to 4000 characters"
        )

    pipeline = get_pipeline()

    state = RunState(skill_id=str(uuid4()))

    state = await start(
        pipeline,
        state,
        request,
        [platform],
    )

    if state.status == "needs_input":

        answers = []

        for question in state.questions:
            print(question["text"])

            text = input("Answer (Enter to skip): ").strip()

            answers.append({
                "question_id": question["id"],
                "text": text or None,
            })

        state = await answer(
            pipeline,
            state,
            answers,
        )

    if state.status != "completed" or state.spec is None:
        raise ValueError(
            state.user_message
            or f"Skill creation stopped: {state.status}"
        )

    return state.spec


def create_skill(
    request: str,
    platform: str,
    output: Path,
) -> Path:

    if output.exists() or output.is_symlink():
        raise FileExistsError(
            "Refusing to overwrite existing SkillSpec"
        )

    spec = asyncio.run(
        create_spec(request, platform)
    )

    output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with output.open("x", encoding="utf-8") as file:
        json.dump(
            spec,
            file,
            indent=2,
            ensure_ascii=False,
        )
        file.write("\n")

    print(f"SkillSpec created: {output}")

    return output
