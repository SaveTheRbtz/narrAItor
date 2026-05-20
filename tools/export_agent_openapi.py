"""Export the narrator FastAPI OpenAPI schema for frontend type generation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from narraitor.agent.app import create_app
from narraitor.agent.config import AgentConfig
from narraitor.agent.models import NarrationRequest, NarrationResponse
from narraitor.voiceover import VoiceOverConfig


class SchemaOnlyNarrator:
    """No-op narrator dependency used only while materializing OpenAPI."""

    async def narrate(self, _request: NarrationRequest) -> NarrationResponse:
        raise RuntimeError("Schema export must not execute narrator calls.")

    def close(self) -> None:
        return None


class SchemaOnlyStateStore:
    """No-op state dependency used only while materializing OpenAPI."""

    def close(self) -> None:
        return None


def main() -> None:
    """Print the FastAPI OpenAPI document as JSON."""
    config = AgentConfig(voiceover=VoiceOverConfig(output_dir=Path("data/voiceover/schema-export")))
    app = create_app(
        SchemaOnlyNarrator(),
        config=config,
        state_store=SchemaOnlyStateStore(),  # type: ignore[arg-type]
    )
    json.dump(app.openapi(), sys.stdout, ensure_ascii=False, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
