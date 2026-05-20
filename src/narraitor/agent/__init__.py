"""Agent-facing narrator service primitives."""

from narraitor.agent.app import create_app
from narraitor.agent.config import (
    AgentConfig,
    AgentContextCompactionConfig,
    AgentContextConfig,
    AgentQwenConfig,
    AgentRagQuerySelectorConfig,
    AgentRetrievalToolConfig,
    AgentRuntimeConfig,
    AgentStorageConfig,
    load_agent_config,
    load_secret_env_files,
)
from narraitor.agent.context import (
    AgentContextCompactor,
    AgentContextEntry,
    AgentContextRecord,
    DuckDBAgentContextStore,
    OpenAIResponsesContextCompactor,
    ScratchAgentSession,
    assistant_response_item,
    event_input_item,
)
from narraitor.agent.knowledge import (
    AgentKnowledgeService,
    AgentKnowledgeTools,
    create_knowledge_service,
    create_knowledge_tools,
)
from narraitor.agent.models import (
    GameplayEvent,
    NarrationRequest,
    NarrationResponse,
    NarrationVoiceOver,
)
from narraitor.agent.prompt import (
    render_agent_input,
    render_durable_event_batch_input,
    render_event_batch,
    render_rag_query_selection_input,
    render_scratch_agent_input,
)
from narraitor.agent.service import (
    AgentFeatureStore,
    NarratorService,
    OpenAIAgentsNarrator,
    OpenAIAgentsNarratorDependencies,
    OpenAIRagQuerySelector,
    RagQuerySelector,
    RagSearchQuery,
)
from narraitor.agent.stats import AgentTelemetry, AgentTelemetryProtocol
from narraitor.voiceover import VoiceOverConfig

__all__ = [
    "AgentConfig",
    "AgentContextCompactionConfig",
    "AgentContextCompactor",
    "AgentContextConfig",
    "AgentContextEntry",
    "AgentContextRecord",
    "AgentFeatureStore",
    "AgentKnowledgeService",
    "AgentKnowledgeTools",
    "AgentQwenConfig",
    "AgentRagQuerySelectorConfig",
    "AgentRetrievalToolConfig",
    "AgentRuntimeConfig",
    "AgentStorageConfig",
    "AgentTelemetry",
    "AgentTelemetryProtocol",
    "DuckDBAgentContextStore",
    "GameplayEvent",
    "NarrationRequest",
    "NarrationResponse",
    "NarrationVoiceOver",
    "NarratorService",
    "OpenAIAgentsNarrator",
    "OpenAIAgentsNarratorDependencies",
    "OpenAIRagQuerySelector",
    "OpenAIResponsesContextCompactor",
    "RagQuerySelector",
    "RagSearchQuery",
    "ScratchAgentSession",
    "VoiceOverConfig",
    "assistant_response_item",
    "create_app",
    "create_knowledge_service",
    "create_knowledge_tools",
    "event_input_item",
    "load_agent_config",
    "load_secret_env_files",
    "render_agent_input",
    "render_durable_event_batch_input",
    "render_event_batch",
    "render_rag_query_selection_input",
    "render_scratch_agent_input",
]
