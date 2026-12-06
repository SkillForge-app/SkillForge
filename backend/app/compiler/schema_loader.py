import json
import re
from pathlib import Path

from backend.app.compiler.platform_schema import PlatformSchema


SCHEMAS_DIR = Path(__file__).parent / "schemas"


def load_platform_schema(platform_name: str) -> PlatformSchema:
    """Load a platform schema safely from the schemas directory."""

    if not isinstance(platform_name, str) or not re.fullmatch(
        r"[a-z0-9_]+", platform_name
    ):
        raise ValueError("Invalid platform name.")

    root = SCHEMAS_DIR.resolve()
    schema_path = (root / f"{platform_name}.json").resolve()

    if schema_path.parent != root:
        raise ValueError("Invalid platform schema path.")

    if not schema_path.is_file():
        raise FileNotFoundError(
            f"Platform schema not found: {platform_name}"
        )

    with schema_path.open("r", encoding="utf-8-sig") as file:
        data = json.load(file)

    return PlatformSchema(
        name=data["name"],
        instruction_file=data["instruction_file"],
        config_file=data["config_file"],
    )
