import math
import re
from typing import Any


VERSION_PATTERN = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
)

SKILL_PATTERN = re.compile(
    r"[a-z0-9][a-z0-9-]{0,63}"
)


def validate_dataset_version(value: Any) -> str:
    if (
        not isinstance(value, str)
        or VERSION_PATTERN.fullmatch(value) is None
        or ".." in value
    ):
        raise ValueError("Invalid benchmark dataset version.")

    return value


def validate_benchmark_config(
    config: dict[str, Any],
) -> dict[str, Any]:
    if "release_dir" in config:
        raise ValueError(
            "Custom benchmark release directories are not allowed."
        )

    if "dataset_version" in config:
        validate_dataset_version(config["dataset_version"])

    if "skill_name" in config:
        name = config["skill_name"]

        if (
            not isinstance(name, str)
            or SKILL_PATTERN.fullmatch(name) is None
        ):
            raise ValueError("Invalid benchmark skill name.")

    if "concurrency" in config:
        value = config["concurrency"]

        if type(value) is not int or not 1 <= value <= 8:
            raise ValueError(
                "Benchmark concurrency must be between 1 and 8."
            )

    if "budget_usd" in config:
        value = config["budget_usd"]

        if (
            type(value) not in (int, float)
            or not 0 < value <= 5
            or not math.isfinite(value)
        ):
            raise ValueError(
                "Invalid benchmark budget."
            )

    return config
