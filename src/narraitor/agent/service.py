"""OpenAI Agents SDK integration for the narrator."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Protocol, Self, cast
from uuid import uuid4

from agents import Agent, ModelSettings, Runner, Tool
from agents.items import (
    ItemHelpers,
    MessageOutputItem,
    RunItem,
    ToolCallItem,
    ToolCallOutputItem,
)
from openai.types.responses.response_create_params import ContextManagement
from openai.types.shared import Reasoning
from pydantic import BaseModel, ConfigDict, Field

from narraitor.agent.config import AgentConfig
from narraitor.agent.context import (
    AgentContextCompactor,
    DuckDBAgentContextStore,
    OpenAIResponsesContextCompactor,
    ScratchAgentSession,
)
from narraitor.agent.flow import AgentFlowLogger, FlowStepKind
from narraitor.agent.knowledge import create_knowledge_service
from narraitor.agent.models import (
    MAX_GAMEPLAY_EVENTS,
    NarrationRequest,
    NarrationResponse,
    NarrationVoiceOver,
)
from narraitor.agent.prompt import (
    RAG_QUERY_SELECTOR_PROMPT,
    load_narrator_prompt,
    render_agent_input,
    render_durable_event_batch_input,
    render_rag_query_selection_input,
    render_scratch_agent_input,
)
from narraitor.agent.stats import AgentTelemetry, AgentTelemetryProtocol
from narraitor.voiceover import VoiceOverResult, WavVoiceOver, create_voiceover

VOICEOVER_URL_PREFIX = "/voiceover"
LOGGER = logging.getLogger(__name__)
UNKNOWN_SEARCH_TEXT = "unknown"
VOICE_STEERING_TAG_PATTERN = re.compile(r"\[[^\]\r\n]{1,240}\]\s*")


class AgentRunError(RuntimeError):
    """Raised when the backing agent cannot produce narration."""


class NarratorRunner(Protocol):
    """Narration runner used by the application service."""

    async def run(self, request: NarrationRequest, *, run_id: str) -> str: ...

    def close(self) -> None: ...


class AgentFeatureStore(Protocol):
    """Mandatory agent feature store for RAG prefetch and knowledge tools."""

    async def search_json(self, query: str) -> str: ...

    def tools(self) -> list[Tool]: ...

    def close(self) -> None: ...


class RagSearchQuery(BaseModel):
    """Scratch-only selector output for automatic RAG prefetch."""

    model_config = ConfigDict(frozen=True)

    search_query: str = Field(
        min_length=1,
        description="Plain text query to use for retrieval prefetch.",
    )


class RagQuerySelector(Protocol):
    """Select the scratch-only RAG prefetch query."""

    async def select(self, request: NarrationRequest, *, run_id: str) -> str: ...


class OpenAIRagQuerySelector:
    """Agents SDK selector for choosing the RAG prefetch query from a retained event batch."""

    def __init__(self, config: AgentConfig) -> None:
        selector_config = config.agent.rag_query_selector
        self._max_turns = selector_config.max_turns
        self._agent = Agent(
            name="Cassian Veyr RAG query selector",
            instructions=RAG_QUERY_SELECTOR_PROMPT,
            model=config.agent.model,
            model_settings=ModelSettings(
                reasoning=Reasoning(effort=selector_config.reasoning_effort)
            ),
            output_type=RagSearchQuery,
        )

    async def select(self, request: NarrationRequest, *, run_id: str) -> str:
        """Choose the query that should drive retrieval prefetch."""
        LOGGER.debug(
            "rag query selector started run_id=%s session_id=%s event_count=%s "
            "new_event_start_index=%s",
            run_id,
            request.session_id,
            len(request.events),
            request.new_event_start_index,
        )
        try:
            result = await Runner.run(
                self._agent,
                render_rag_query_selection_input(request),
                max_turns=self._max_turns,
            )
            search_query = RagSearchQuery.model_validate(result.final_output).search_query.strip()
        except Exception as exc:
            LOGGER.exception(
                "rag query selector failed run_id=%s session_id=%s",
                run_id,
                request.session_id,
            )
            raise AgentRunError("OpenAI RAG query selector failed.") from exc
        if not search_query:
            raise AgentRunError("OpenAI RAG query selector returned an empty query.")
        LOGGER.info(
            "rag query selected run_id=%s session_id=%s retrieval_query=%s "
            "event_count=%s new_event_start_index=%s",
            run_id,
            request.session_id,
            _log_text(search_query),
            len(request.events),
            request.new_event_start_index,
        )
        return search_query


@dataclass(frozen=True)
class OpenAIAgentsNarratorDependencies:
    """Runtime dependencies for the OpenAI narrator runner."""

    instructions: str
    feature_store: AgentFeatureStore
    state_store: DuckDBAgentContextStore
    context_compactor: AgentContextCompactor
    rag_query_selector: RagQuerySelector
    telemetry: AgentTelemetryProtocol


class OpenAIAgentsNarrator:
    """Narrator runner backed by the OpenAI Agents SDK."""

    def __init__(
        self,
        config: AgentConfig,
        *,
        dependencies: OpenAIAgentsNarratorDependencies,
    ) -> None:
        self._config = config
        self._context_store = dependencies.state_store
        self._context_compactor = dependencies.context_compactor
        self._feature_store = dependencies.feature_store
        self._rag_query_selector = dependencies.rag_query_selector
        self._telemetry = dependencies.telemetry
        self._flow_logger = dependencies.state_store
        context_management: list[ContextManagement] = [
            ContextManagement(
                type="compaction",
                compact_threshold=config.agent.context.compaction.max_serialized_chars,
            )
        ]
        self._agent = Agent(
            name="Cassian Veyr",
            instructions=dependencies.instructions,
            model=config.agent.model,
            model_settings=ModelSettings(
                reasoning=Reasoning(effort=config.agent.reasoning_effort),
                context_management=context_management,
            ),
            tools=dependencies.feature_store.tools(),
        )

    @classmethod
    def from_config(
        cls,
        config: AgentConfig,
        *,
        telemetry: AgentTelemetryProtocol,
        state_store: DuckDBAgentContextStore,
    ) -> Self:
        """Create the production narrator with all mandatory runtime features."""
        return cls(
            config,
            dependencies=OpenAIAgentsNarratorDependencies(
                instructions=load_narrator_prompt(
                    inworld_voice_steering=(
                        config.voiceover.instructions
                        if config.voiceover.provider == "inworld"
                        else None
                    )
                ),
                feature_store=create_knowledge_service(config),
                state_store=state_store,
                context_compactor=OpenAIResponsesContextCompactor(config.agent.model),
                rag_query_selector=OpenAIRagQuerySelector(config),
                telemetry=telemetry,
            ),
        )

    def close(self) -> None:
        """Close owned local resources."""
        self._context_store.close()
        self._feature_store.close()

    async def run(self, request: NarrationRequest, *, run_id: str) -> str:
        """Run one narrator turn through the Agents SDK."""
        LOGGER.info(
            "agent run started run_id=%s session_id=%s event_count=%s latest_event_type=%s",
            run_id,
            request.session_id,
            len(request.events),
            request.events[-1].type,
        )
        durable_event_batch_text = render_durable_event_batch_input(request)
        selector_prompt = render_rag_query_selection_input(request)
        selector_started = perf_counter()
        search_query = await self._rag_query_selector.select(request, run_id=run_id)
        await _safe_record_flow_step(
            self._flow_logger,
            run_id,
            kind="selector",
            title="Selected RAG search query",
            input={
                "prompt": selector_prompt,
                "new_event_start_index": request.new_event_start_index,
                "event_count": len(request.events),
            },
            output={"search_query": search_query},
            elapsed_ms=_elapsed_ms(selector_started),
        )
        prefetch_started = perf_counter()
        prefetched_knowledge = await self._prefetch_knowledge(
            request,
            search_query,
            run_id=run_id,
        )
        await _safe_record_flow_step(
            self._flow_logger,
            run_id,
            kind="rag",
            title="Prefetched local RAG evidence",
            input={"query": search_query},
            output={
                "skipped": not should_prefetch_knowledge(search_query),
                "result": _jsonish(prefetched_knowledge),
            },
            elapsed_ms=_elapsed_ms(prefetch_started),
        )
        scratch_input = render_scratch_agent_input(
            request,
            search_query=search_query,
            prefetched_knowledge=prefetched_knowledge,
        )
        await _safe_record_flow_step(
            self._flow_logger,
            run_id,
            kind="prompt",
            title="Built scratch model input",
            input={
                "durable_event_batch_input": durable_event_batch_text,
                "system_prompt": self._agent.instructions,
            },
            output={"scratch_input": scratch_input},
        )
        try:
            run_started = perf_counter()
            with self._telemetry.agent_run(
                request,
                run_id=run_id,
                model=self._config.agent.model,
                max_turns=self._config.agent.max_turns,
            ):
                result = await Runner.run(
                    self._agent,
                    scratch_input,
                    max_turns=self._config.agent.max_turns,
                    session=await self._scratch_session(request, run_id=run_id),
                )
        except Exception as exc:
            await _safe_record_flow_step(
                self._flow_logger,
                run_id,
                kind="error",
                title="Narrator model run failed",
                output={"error": str(exc)},
            )
            LOGGER.exception("agent run failed run_id=%s session_id=%s", run_id, request.session_id)
            raise AgentRunError("OpenAI narrator agent failed.") from exc

        output = str(result.final_output).strip()
        if not output:
            LOGGER.error(
                "agent run returned empty output run_id=%s session_id=%s",
                run_id,
                request.session_id,
            )
            raise AgentRunError("OpenAI narrator agent returned an empty response.")
        await _safe_record_flow_step(
            self._flow_logger,
            run_id,
            kind="model",
            title="Generated narrator response",
            input={
                "model": self._config.agent.model,
                "reasoning_effort": self._config.agent.reasoning_effort,
                "max_turns": self._config.agent.max_turns,
            },
            output={
                "final_output": output,
                "new_items": [
                    _run_item_payload(index, item)
                    for index, item in enumerate(_result_new_items(result), 1)
                ],
                "usage": [
                    _jsonable(cast(object, getattr(response, "usage", None)))
                    for response in _result_raw_responses(result)
                ],
            },
            elapsed_ms=_elapsed_ms(run_started),
        )
        with self._telemetry.context_commit(request, run_id=run_id):
            await self._context_store.commit_turn(
                request,
                run_id=run_id,
                event_text=durable_event_batch_text,
                assistant_text=output,
            )
        await _safe_record_flow_step(
            self._flow_logger,
            run_id,
            kind="context",
            title="Committed durable event batch and reply",
            input={"event_text": durable_event_batch_text, "assistant_text": output},
            output={"committed_items": ["event", "assistant"]},
        )
        if len(request.events) >= MAX_GAMEPLAY_EVENTS:
            await self._force_context_compaction(request, run_id=run_id)
        LOGGER.info(
            "agent run completed run_id=%s session_id=%s output_chars=%s phrase=%s",
            run_id,
            request.session_id,
            len(output),
            _log_text(output),
        )
        return output

    async def _scratch_session(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
    ) -> ScratchAgentSession:
        context = self._config.agent.context
        with self._telemetry.scratch_session(request, run_id=run_id) as observation:
            with self._telemetry.context_compaction(
                request,
                run_id=run_id,
                forced=False,
            ) as compaction_observation:
                compacted = await self._context_store.compact_if_needed(
                    request,
                    max_serialized_chars=context.compaction.max_serialized_chars,
                    tail_turns=context.compaction.tail_turns,
                    compactor=self._context_compactor,
                )
                compaction_observation.set_attribute("compacted", compacted)
            if compacted:
                self._telemetry.record_context_compaction(request, forced=False)
                LOGGER.info(
                    "agent context compacted run_id=%s session_id=%s forced=false",
                    run_id,
                    request.session_id,
                )
            items = await self._context_store.get_items(request.session_id)
            observation.set_attribute("context_items", len(items))
            await _safe_record_flow_step(
                self._flow_logger,
                run_id,
                kind="context",
                title="Prepared scratch context",
                output={
                    "compacted": compacted,
                    "context_items": len(items),
                },
            )
            return ScratchAgentSession(request.session_id, items)

    async def _force_context_compaction(self, request: NarrationRequest, *, run_id: str) -> None:
        try:
            with self._telemetry.context_compaction(
                request,
                run_id=run_id,
                forced=True,
            ) as observation:
                compacted = await self._context_store.compact(
                    request,
                    tail_turns=0,
                    compactor=self._context_compactor,
                )
                observation.set_attribute("compacted", compacted)
        except Exception as exc:
            LOGGER.exception(
                "forced agent context compaction failed run_id=%s session_id=%s",
                run_id,
                request.session_id,
            )
            raise AgentRunError("OpenAI narrator context compaction failed.") from exc
        if compacted:
            self._telemetry.record_context_compaction(request, forced=True)
            LOGGER.info(
                "agent context compacted run_id=%s session_id=%s forced=true",
                run_id,
                request.session_id,
            )
        await _safe_record_flow_step(
            self._flow_logger,
            run_id,
            kind="context",
            title="Forced canonical context compaction",
            input={"reason": "retained event limit reached"},
            output={"compacted": compacted},
        )

    async def _prefetch_knowledge(
        self,
        request: NarrationRequest,
        query: str,
        *,
        run_id: str,
    ) -> str:
        skipped = not should_prefetch_knowledge(query)
        with self._telemetry.rag_prefetch(
            request,
            run_id=run_id,
            query_length=len(query),
        ) as observation:
            observation.set_attribute("skipped", skipped)
            if skipped:
                observation.set_attribute("skip_reason", "unknown_search_text")
                result = empty_knowledge_result_json(query)
            else:
                result = await self._feature_store.search_json(query)
        LOGGER.debug(
            "agent rag prefetch completed run_id=%s session_id=%s "
            "query_length=%s skipped=%s result_chars=%s",
            run_id,
            request.session_id,
            len(query),
            skipped,
            len(result),
        )
        return result


class NarratorService:
    """Application service for narration requests."""

    def __init__(  # noqa: PLR0913
        self,
        runner: NarratorRunner,
        *,
        voiceover: WavVoiceOver,
        voiceover_dir: Path,
        telemetry: AgentTelemetryProtocol,
        state_store: AgentFlowLogger,
        model: str | None = None,
        strip_audio_markup_for_subtitles: bool = False,
    ) -> None:
        self._runner = runner
        self._voiceover = voiceover
        self._voiceover_dir = voiceover_dir
        self._telemetry = telemetry
        self._state_store = state_store
        self._model = model
        self._strip_audio_markup_for_subtitles = strip_audio_markup_for_subtitles

    @classmethod
    def from_config(cls, config: AgentConfig, *, state_store: DuckDBAgentContextStore) -> Self:
        """Create the production app service from typed config."""
        telemetry = AgentTelemetry()
        return cls(
            OpenAIAgentsNarrator.from_config(
                config,
                telemetry=telemetry,
                state_store=state_store,
            ),
            voiceover=create_voiceover(config.voiceover),
            voiceover_dir=config.voiceover.output_dir,
            telemetry=telemetry,
            state_store=state_store,
            model=config.agent.model,
            strip_audio_markup_for_subtitles=config.voiceover.provider == "inworld",
        )

    def close(self) -> None:
        """Close owned runner resources."""
        self._runner.close()

    async def narrate(self, request: NarrationRequest) -> NarrationResponse:
        """Generate one narration response."""
        run_id = uuid4().hex
        event_input = render_agent_input(request)
        with self._telemetry.narration_request(request, run_id=run_id) as observation:
            await _safe_start_flow_run(
                self._state_store,
                request,
                run_id=run_id,
                event_input=event_input,
            )
            try:
                text = await self._runner.run(request, run_id=run_id)
            except Exception:
                self._telemetry.record_error(request, stage="agent_run")
                await _safe_fail_flow_run(
                    self._state_store,
                    run_id,
                    error="agent_run failed",
                )
                LOGGER.exception(
                    "narration failed before voiceover run_id=%s session_id=%s",
                    run_id,
                    request.session_id,
                )
                raise
            subtitle_text = (
                strip_voice_steering_tags(text) if self._strip_audio_markup_for_subtitles else text
            )
            try:
                voice_started = perf_counter()
                with self._telemetry.voiceover(request, run_id=run_id, text_chars=len(text)):
                    voiceover = await asyncio.to_thread(
                        self._voiceover.create_wav,
                        text,
                        self._voiceover_dir / f"{run_id}.wav",
                    )
                response_voiceover = _response_voiceover(voiceover)
                await _safe_record_flow_step(
                    self._state_store,
                    run_id,
                    kind="voiceover",
                    title="Generated narrator voiceover",
                    input={"text": text},
                    output=response_voiceover.model_dump(mode="json"),
                    elapsed_ms=_elapsed_ms(voice_started),
                )
            except Exception:
                self._telemetry.record_error(request, stage="voiceover")
                await _safe_fail_flow_run(
                    self._state_store,
                    run_id,
                    error="voiceover failed",
                )
                LOGGER.exception(
                    "voiceover failed run_id=%s session_id=%s text_chars=%s",
                    run_id,
                    request.session_id,
                    len(text),
                )
                raise
            observation.set_attribute("output_chars", len(text))
            observation.set_attribute("voiceover_bytes", voiceover.size_bytes)
            observation.set_attribute("voiceover_duration_ms", voiceover.duration_ms)
            self._telemetry.record_voiceover(request, size_bytes=voiceover.size_bytes)
            self._telemetry.record_success(request, output_chars=len(text))
            await _safe_complete_flow_run(
                self._state_store,
                run_id,
                voiceover=response_voiceover,
            )
        LOGGER.info(
            "narration completed "
            "run_id=%s session_id=%s output_chars=%s voiceover_bytes=%s "
            "voiceover_duration_ms=%s phrase=%s",
            run_id,
            request.session_id,
            len(text),
            voiceover.size_bytes,
            voiceover.duration_ms,
            _log_text(text),
        )
        return NarrationResponse(
            run_id=run_id,
            text=text,
            subtitle_text=subtitle_text,
            model=self._model or type(self._runner).__name__,
            voiceover=response_voiceover,
        )


async def _safe_start_flow_run(
    flow_logger: AgentFlowLogger,
    request: NarrationRequest,
    *,
    run_id: str,
    event_input: str,
) -> None:
    try:
        await flow_logger.start_run(request, run_id=run_id, event_input=event_input)
    except Exception:
        LOGGER.exception(
            "agent flow start failed run_id=%s session_id=%s",
            run_id,
            request.session_id,
        )


async def _safe_record_flow_step(  # noqa: PLR0913
    flow_logger: AgentFlowLogger,
    run_id: str,
    *,
    kind: FlowStepKind,
    title: str,
    input: object = None,
    output: object = None,
    elapsed_ms: int | None = None,
) -> None:
    try:
        await flow_logger.record_step(
            run_id,
            kind=kind,
            title=title,
            input=input,
            output=output,
            elapsed_ms=elapsed_ms,
        )
    except Exception:
        LOGGER.exception(
            "agent flow step failed run_id=%s kind=%s title=%s",
            run_id,
            kind,
            title,
        )


async def _safe_complete_flow_run(
    flow_logger: AgentFlowLogger,
    run_id: str,
    *,
    voiceover: NarrationVoiceOver,
) -> None:
    try:
        await flow_logger.complete_run(run_id, voiceover=voiceover)
    except Exception:
        LOGGER.exception("agent flow completion failed run_id=%s", run_id)


async def _safe_fail_flow_run(
    flow_logger: AgentFlowLogger,
    run_id: str,
    *,
    error: str,
) -> None:
    try:
        await flow_logger.fail_run(run_id, error=error)
    except Exception:
        LOGGER.exception("agent flow failure update failed run_id=%s error=%s", run_id, error)


def should_prefetch_knowledge(query: str) -> bool:
    """Return false for sentinel values that should never hit retrieval."""
    return query.strip().casefold() != UNKNOWN_SEARCH_TEXT


def strip_voice_steering_tags(text: str) -> str:
    """Remove TTS steering and non-verbal tags from subtitle/display text."""
    stripped = VOICE_STEERING_TAG_PATTERN.sub("", text).strip()
    return stripped or text.strip()


def empty_knowledge_result_json(query: str) -> str:
    """Render an empty knowledge result with the same shape as the search tool."""
    return json.dumps(
        {"query": query, "hits": []},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _response_voiceover(result: VoiceOverResult) -> NarrationVoiceOver:
    return NarrationVoiceOver(
        path=result.path,
        url=f"{VOICEOVER_URL_PREFIX}/{result.path.name}",
        model=result.model,
        voice=result.voice,
        format=result.format,
        size_bytes=result.size_bytes,
        text_chars=result.text_chars,
        duration_ms=result.duration_ms,
    )


def _log_text(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _run_item_payload(index: int, item: RunItem) -> dict[str, object]:
    item_type = str(getattr(item, "type", type(item).__name__))
    if isinstance(item, ToolCallItem):
        return {
            "index": index,
            "kind": "tool_call",
            "title": f"Tool call: {item.tool_name or 'unknown'}",
            "tool_name": item.tool_name,
            "call_id": item.call_id,
            "raw": _jsonable(getattr(item, "raw_item", None)),
        }
    if isinstance(item, ToolCallOutputItem):
        return {
            "index": index,
            "kind": "tool_output",
            "title": "Tool output",
            "call_id": item.call_id,
            "output": _jsonable(item.output),
        }
    if isinstance(item, MessageOutputItem):
        return {
            "index": index,
            "kind": "message",
            "title": "Assistant message",
            "text": ItemHelpers.text_message_output(item),
            "raw": _jsonable(getattr(item, "raw_item", None)),
        }
    if item_type == "reasoning_item":
        return {
            "index": index,
            "kind": "reasoning",
            "title": "Reasoning item",
            "text": "Reasoning metadata was emitted. Hidden reasoning text is not displayed.",
        }
    return {
        "index": index,
        "kind": item_type,
        "title": item_type.replace("_", " "),
        "raw": _jsonable(getattr(item, "raw_item", None)),
    }


def _result_new_items(result: object) -> list[RunItem]:
    return cast(list[RunItem], getattr(result, "new_items", []))


def _result_raw_responses(result: object) -> list[object]:
    return cast(list[object], getattr(result, "raw_responses", []))


def _jsonish(text: str) -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _jsonable(value: object) -> object:
    result: object
    if isinstance(value, BaseModel):
        result = _jsonable(value.model_dump(mode="json", exclude_none=True))
    elif isinstance(value, Mapping):
        mapping = cast(Mapping[object, object], value)
        result = {str(key): _jsonable(item) for key, item in mapping.items()}
    elif isinstance(value, list | tuple):
        sequence = cast(list[object] | tuple[object, ...], value)
        result = [_jsonable(item) for item in sequence]
    elif isinstance(value, Path):
        result = str(value)
    elif isinstance(value, str | int | float | bool) or value is None:
        result = value
    else:
        result = str(value)
    return result


def _elapsed_ms(started: float) -> int:
    return round((perf_counter() - started) * 1000)
