import type { components } from "./api-types";
import { html, render as renderTemplate } from "uhtml";

type AgentFlowSessionSummary = components["schemas"]["AgentFlowSessionSummary"];
type AgentFlowEvent = components["schemas"]["AgentFlowEvent"];
type AgentFlowRun = components["schemas"]["AgentFlowRun"];
type AgentFlowRunDetail = components["schemas"]["AgentFlowRunDetail"];
type AgentFlowStep = components["schemas"]["AgentFlowStep"];
type NarrationResponse = components["schemas"]["NarrationResponse"];
type FlowRunStatus = components["schemas"]["FlowRunStatus"];
type GameplayEvent = components["schemas"]["GameplayEvent"];
type Template = ReturnType<typeof html>;

interface RagHitSummary {
  document_id: unknown;
  chunk_index: unknown;
  title: unknown;
  score: unknown;
  text: string;
}

interface RagSummary {
  skipped: boolean;
  hit_count: number;
  top_hits: RagHitSummary[];
}

interface ToolCallView {
  sequence: number;
  name: string;
  callId: string;
  arguments: unknown;
  output: unknown;
  outputIndex: number | null;
  hasError: boolean;
}

interface AppState {
  sessions: AgentFlowSessionSummary[];
  runs: AgentFlowRun[];
  events: AgentFlowEvent[];
  selectedSessionId: string | null;
  selectedRunId: string | null;
  runDetail: AgentFlowRunDetail | null;
  collapsedEvents: Set<string>;
  expandedBatches: Set<string>;
  collapsedBatches: Set<string>;
  inspectorHidden: boolean;
  sidebarHidden: boolean;
  autoRefresh: boolean;
  playingRunId: string | null;
  voiceoverMenuKey: string | null;
  retryMenuRunId: string | null;
  retryingRunIds: Set<string>;
  retryErrors: Map<string, string>;
}

interface UiNodes {
  shell: HTMLElement;
  sidebar: HTMLElement;
  sidebarToggle: HTMLButtonElement;
  sessions: HTMLElement;
  runs: HTMLElement;
  summary: HTMLElement;
  currentSession: HTMLElement;
  sessionFilter: HTMLInputElement;
  refresh: HTMLButtonElement;
  autoRefresh: HTMLButtonElement;
  closeInspector: HTMLButtonElement;
  contentGrid: HTMLElement;
  paneResizer: HTMLElement;
  inspector: HTMLElement;
  inspectorSubtitle: HTMLElement;
  runDetail: HTMLElement;
}

const SIDEBAR_HIDDEN_STORAGE_KEY = "narraitor.flow.sidebarHidden";
const PANE_WIDTH_STORAGE_KEY = "narraitor.flow.runsPaneWidth";
const MIN_TIMELINE_PANE_WIDTH = 360;
const MIN_INSPECTOR_PANE_WIDTH = 360;
const PANE_RESIZE_STEP = 32;
const RUN_LIST_LIMIT = 20;
const EVENT_LIST_LIMIT = 1000;

const state: AppState = {
  sessions: [],
  runs: [],
  events: [],
  selectedSessionId: null,
  selectedRunId: null,
  runDetail: null,
  collapsedEvents: new Set<string>(),
  expandedBatches: new Set<string>(),
  collapsedBatches: new Set<string>(),
  inspectorHidden: false,
  sidebarHidden: localStorage.getItem(SIDEBAR_HIDDEN_STORAGE_KEY) === "true",
  autoRefresh: true,
  playingRunId: null,
  voiceoverMenuKey: null,
  retryMenuRunId: null,
  retryingRunIds: new Set<string>(),
  retryErrors: new Map<string, string>(),
};

let activeVoiceover: HTMLAudioElement | null = null;
let refreshInFlight = false;
let paneResizeActive = false;

const nodes: UiNodes = {
  shell: requiredElement(".shell", HTMLElement),
  sidebar: requiredElement(".sidebar", HTMLElement),
  sidebarToggle: requiredElement("#sidebar-toggle", HTMLButtonElement),
  sessions: requiredElement("#sessions", HTMLElement),
  runs: requiredElement("#runs", HTMLElement),
  summary: requiredElement("#summary", HTMLElement),
  currentSession: requiredElement("#current-session", HTMLElement),
  sessionFilter: requiredElement("#session-filter", HTMLInputElement),
  refresh: requiredElement("#refresh", HTMLButtonElement),
  autoRefresh: requiredElement("#auto-refresh", HTMLButtonElement),
  closeInspector: requiredElement("#close-inspector", HTMLButtonElement),
  contentGrid: requiredElement(".content-grid", HTMLElement),
  paneResizer: requiredElement("#pane-resizer", HTMLElement),
  inspector: requiredElement(".inspector", HTMLElement),
  inspectorSubtitle: requiredElement("#inspector-subtitle", HTMLElement),
  runDetail: requiredElement("#run-detail", HTMLElement),
};

restorePaneWidth();
updateSidebarVisibility();

async function api<T>(path: string): Promise<T> {
  const response = await fetch(path, { headers: { accept: "application/json" } });
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}`);
  }
  const payload: unknown = await response.json();
  return payload as T;
}

async function postApi<T>(path: string): Promise<T> {
  const response = await fetch(path, { method: "POST", headers: { accept: "application/json" } });
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}: ${await response.text()}`);
  }
  const payload: unknown = await response.json();
  return payload as T;
}

async function refreshAll({
  keepSelection = true,
}: { keepSelection?: boolean } = {}): Promise<void> {
  if (refreshInFlight) {
    return;
  }

  refreshInFlight = true;
  updateRefreshControls();
  try {
    try {
      state.sessions = await api<AgentFlowSessionSummary[]>("/api/playthrough/sessions");
      if (
        !keepSelection ||
        !state.sessions.some((item) => item.session_id === state.selectedSessionId)
      ) {
        state.selectedSessionId = state.sessions[0]?.session_id ?? null;
        state.selectedRunId = null;
        state.runDetail = null;
        clearExpansionState();
      }
      await refreshSessionData();
    } catch (error: unknown) {
      renderLoadError(error);
      return;
    }

    try {
      render();
    } catch (error: unknown) {
      renderRenderError(error);
    }
  } finally {
    refreshInFlight = false;
    updateRefreshControls();
  }
}

async function refreshSessionData(): Promise<void> {
  const sessionId = state.selectedSessionId;
  if (sessionId === null) {
    state.runs = [];
    state.events = [];
    state.runDetail = null;
    clearExpansionState();
    return;
  }

  const query = `session_id=${encodeURIComponent(sessionId)}`;
  const [runs, events] = await Promise.all([
    api<AgentFlowRun[]>(`/api/playthrough/runs?${query}&limit=${RUN_LIST_LIMIT}`),
    api<AgentFlowEvent[]>(`/api/playthrough/events?${query}&limit=${EVENT_LIST_LIMIT}`),
  ]);
  state.runs = runs;
  state.events = events;

  if (!state.selectedRunId || !runs.some((run) => run.run_id === state.selectedRunId)) {
    state.selectedRunId = runs[0]?.run_id ?? null;
  }
  state.runDetail = state.selectedRunId
    ? await api<AgentFlowRunDetail>(
        `/api/playthrough/runs/${encodeURIComponent(state.selectedRunId)}`,
      )
    : null;
}

function render(): void {
  updateRefreshControls();
  updateSidebarVisibility();
  nodes.contentGrid.classList.toggle("inspector-hidden", state.inspectorHidden);
  nodes.inspector.classList.toggle("hidden", state.inspectorHidden);
  nodes.paneResizer.classList.toggle("hidden", state.inspectorHidden);
  renderSessions();
  renderSummary();
  renderRuns();
  renderDetail();
}

function renderSessions(): void {
  const filter = nodes.sessionFilter.value.trim().toLowerCase();
  const sessions = state.sessions.filter((session) =>
    `${session.session_id} ${session.save_id}`.toLowerCase().includes(filter),
  );

  renderView(
    nodes.sessions,
    sessions.length === 0
      ? empty("No sessions yet.")
      : html`${sessions.map(
          (session) => html`
            <button
              type="button"
              class=${sessionItemClass(session)}
              @click=${() => {
                void selectSession(session.session_id);
              }}
            >
              <div class="session-name">${session.session_id}</div>
              <div class="session-meta">
                <span>${session.save_id}</span>
                <span>${session.event_count} events</span>
                <span>${session.run_count} runs</span>
              </div>
            </button>
          `,
        )}`,
  );
}

async function selectSession(sessionId: string): Promise<void> {
  state.selectedSessionId = sessionId;
  state.selectedRunId = null;
  state.runDetail = null;
  clearExpansionState();
  await refreshSessionData();
  render();
}

function renderSummary(): void {
  const session = state.sessions.find((item) => item.session_id === state.selectedSessionId);
  const bufferedEventCount = bufferedEvents().length;
  nodes.currentSession.textContent = session
    ? `${session.session_id} / ${session.save_id}`
    : "No session selected";

  const values: [string, string | number][] = [
    ["Events", session?.event_count ?? 0],
    ["Buffered", bufferedEventCount],
    ["Runs", session?.run_count ?? 0],
    ["Last seen", session ? formatTime(session.last_seen_at) : "None"],
    ["Latest reply", session?.latest_response ?? "None"],
  ];
  renderView(
    nodes.summary,
    html`${values.map(
      ([label, value]) => html`
        <div class="metric">
          <div class="metric-label">${label}</div>
          <div class="metric-value" title=${String(value)}>${String(value)}</div>
        </div>
      `,
    )}`,
  );
}

function renderRuns(): void {
  if (!state.selectedSessionId) {
    renderView(nodes.runs, empty("Waiting for Skyrim events."));
    return;
  }
  const pendingEvents = bufferedEvents();
  if (state.runs.length === 0 && pendingEvents.length === 0) {
    renderView(nodes.runs, empty("No narration runs for this session yet."));
    return;
  }

  renderView(
    nodes.runs,
    html`${pendingEvents.length > 0 ? bufferingCard(pendingEvents) : ""}
    ${state.runs.map((run) => {
      const batchKey = `batch:${run.run_id}`;
      return html`
        <article
          class=${runCardClass(run, batchKey)}
          data-run-id=${run.run_id}
          data-batch-key=${batchKey}
          data-status=${run.status}
          tabindex="0"
          @click=${() => {
            void selectRun(run.run_id);
          }}
          @keydown=${(event: KeyboardEvent) => {
            handleRunKeydown(event, run.run_id);
          }}
        >
          <div
            class="run-head"
            @click=${(event: MouseEvent) => {
              handleBatchHeaderClick(event, run, batchKey);
            }}
          >
            <div class="run-title">${runTitle(run)}</div>
            <div class="run-actions">
              ${voiceoverButton(run, `card-head:${run.run_id}`)} ${statusControl(run)}
            </div>
          </div>
          <div class="run-body">
            <div class="run-meta">
              <span class="chip">${run.event_count} events</span>
              <span class="chip">${newEventCount(run)} new</span>
              <span class="chip">${run.location}</span>
              <span class="chip">${run.game_time}</span>
            </div>
            ${eventList(newEvents(run), run.new_event_start_index, `run:${run.run_id}`)}
            <div class="narration-reply">
              <div class="reply">
                ${run.response_text ?? run.error ?? "Run is still in progress."}
              </div>
              ${voiceoverButton(run, `card-reply:${run.run_id}`)}
            </div>
          </div>
        </article>
      `;
    })}`,
  );
}

function bufferingCard(events: readonly AgentFlowEvent[]): Template {
  const latest = events.at(-1);
  return html`
    <article class="run-card buffering" data-status="buffering">
      <div class="run-head">
        <div class="run-title">${bufferingTitle(events)}</div>
        <div class="run-actions"><span class="chip buffering">buffering</span></div>
      </div>
      <div class="run-body">
        <div class="run-meta">
          <span class="chip">${events.length} pending</span>
          <span class="chip">waiting for narration poll</span>
          <span class="chip">${latest?.location ?? "unknown"}</span>
          <span class="chip">${latest?.game_time ?? "00:00"}</span>
        </div>
        ${rawEventList(events, `buffer:${state.selectedSessionId ?? "session"}`)}
      </div>
    </article>
  `;
}

function bufferingTitle(events: readonly AgentFlowEvent[]): string {
  const first = events[0];
  if (first === undefined) {
    return "Buffering events before next narration";
  }
  const suffix = events.length === 1 ? "event" : "events";
  return `Buffering ${events.length} ${suffix}: ${first.event_type}: ${first.search_text}`;
}

async function selectRun(runId: string): Promise<void> {
  state.selectedRunId = runId;
  state.inspectorHidden = false;
  state.runDetail = await api<AgentFlowRunDetail>(
    `/api/playthrough/runs/${encodeURIComponent(runId)}`,
  );
  render();
}

function renderDetail(): void {
  const detail = state.runDetail;
  if (!detail) {
    nodes.inspectorSubtitle.textContent = "Select a run to inspect.";
    nodes.runDetail.className = "run-detail empty";
    renderView(nodes.runDetail, empty("No run selected."));
    return;
  }

  const { run } = detail;
  nodes.inspectorSubtitle.textContent = `${run.run_id.slice(0, 12)} / ${run.status}`;
  nodes.runDetail.className = "run-detail";
  renderView(
    nodes.runDetail,
    html`
      <div class="flow-stack">
        ${flowOverview(run)} ${detail.steps.map((step) => flowStep(step, run))}
      </div>
    `,
  );
}

function flowOverview(run: AgentFlowRun): Template {
  return html`
    <details class="flow-step" .open=${run.status !== "completed"}>
      <summary>
        <span class="step-index">0</span>
        <span class="step-title">Event batch and narrator reply</span>
        <span class="flow-summary-actions">
          ${voiceoverButton(run, `detail-head:${run.run_id}`)} ${statusControl(run)}
        </span>
      </summary>
      <div class="step-body">
        <div class="data-block">
          <h4>New events</h4>
          ${eventList(newEvents(run), run.new_event_start_index, `detail:${run.run_id}`)}
        </div>
        <div class="data-block">
          <div class="data-block-head">
            <h4>Model reply</h4>
            ${voiceoverButton(run, `detail-reply:${run.run_id}`)}
          </div>
          <pre>${run.response_text ?? run.error ?? "No response yet."}</pre>
        </div>
      </div>
    </details>
  `;
}

function flowStep(step: AgentFlowStep, run: AgentFlowRun): Template {
  return html`
    <details class="flow-step" .open=${run.status !== "completed" && importantStep(step)}>
      <summary>
        <span class="step-index">${step.step_index}</span>
        <span class="step-title">${step.title}</span>
        <span class="step-kind"
          >${step.kind}${step.elapsed_ms === null ? "" : ` / ${step.elapsed_ms} ms`}</span
        >
      </summary>
      <div class="step-body">
        ${flowStepSummary(step)} ${step.kind === "model" ? toolCallSection(step) : ""}
        <div class="split">
          <div class="data-block">
            <h4>Input</h4>
            <pre>${formatPayload(step.input)}</pre>
          </div>
          <div class="data-block">
            <h4>Output</h4>
            <pre>${formatPayload(stepOutputForDisplay(step))}</pre>
          </div>
        </div>
      </div>
    </details>
  `;
}

function flowStepSummary(step: AgentFlowStep): Template | "" {
  if (step.kind === "selector") {
    return summaryBlock(
      "RAG search query",
      recordValue(step.output, "search_query") ?? step.output,
    );
  }
  if (step.kind === "rag") {
    return summaryBlock("RAG evidence", summarizeRag(step.output));
  }
  if (step.kind === "model") {
    return summaryBlock("Model reply", recordValue(step.output, "final_output") ?? "");
  }
  if (step.kind === "prompt") {
    const scratchInput = recordValue(step.output, "scratch_input");
    return summaryBlock("Prompt", {
      scratch_input_chars: typeof scratchInput === "string" ? scratchInput.length : 0,
    });
  }
  return "";
}

function summaryBlock(title: string, value: unknown): Template {
  return html`
    <div class="data-block">
      <h4>${title}</h4>
      <pre>${formatPayload(value)}</pre>
    </div>
  `;
}

function toolCallSection(step: AgentFlowStep): Template | "" {
  const calls = toolCallsFromStep(step);
  if (calls.length === 0) {
    return "";
  }

  return html`
    <section class="tool-section" aria-label="Tool calls">
      <div class="tool-section-head">
        <h4>Tool calls</h4>
        <span class="tool-count">${calls.length}</span>
      </div>
      <div class="tool-list">
        ${calls.map(
          (call) => html`
            <details class=${call.hasError ? "tool-row error" : "tool-row"} .open=${call.hasError}>
              <summary>
                <span class="tool-index">${call.sequence}</span>
                <span class="tool-name">${call.name}</span>
                <span class="tool-id">${call.callId}</span>
                <span class=${call.hasError ? "tool-status error" : "tool-status"}>
                  ${toolStatus(call)}
                </span>
              </summary>
              <div class="tool-detail">
                <div class="data-block">
                  <h5>Arguments</h5>
                  <pre>${formatPayload(call.arguments)}</pre>
                </div>
                <div class="data-block">
                  <h5>Output</h5>
                  <pre>${formatPayload(call.output ?? "No tool output recorded.")}</pre>
                </div>
              </div>
            </details>
          `,
        )}
      </div>
    </section>
  `;
}

function toolCallsFromStep(step: AgentFlowStep): ToolCallView[] {
  const items = stepNewItems(step);
  const outputsByCallId = new Map<string, Record<string, unknown>>();
  for (const item of items) {
    if (item["kind"] !== "tool_output") {
      continue;
    }
    const callId = inlineText(item["call_id"]);
    if (callId) {
      outputsByCallId.set(callId, item);
    }
  }

  return items
    .filter((item) => item["kind"] === "tool_call")
    .map((item, index) => {
      const callId = inlineText(item["call_id"]);
      const outputItem = outputsByCallId.get(callId);
      const output = jsonish(outputItem?.["output"]);
      return {
        sequence: numberValue(item["index"]) ?? index + 1,
        name: inlineText(item["tool_name"] ?? item["title"]) || "unknown tool",
        callId: callId || "no call id",
        arguments: toolCallArguments(item),
        output,
        outputIndex: outputItem ? numberValue(outputItem["index"]) : null,
        hasError: toolOutputHasError(output),
      };
    });
}

function stepNewItems(step: AgentFlowStep): Record<string, unknown>[] {
  return asRecords(recordValue(step.output, "new_items"));
}

function toolCallArguments(item: Record<string, unknown>): unknown {
  const raw = asRecord(item["raw"]);
  return jsonish(raw?.["arguments"] ?? raw?.["input"] ?? raw?.["args"] ?? {});
}

function toolStatus(call: ToolCallView): string {
  if (call.outputIndex === null) {
    return "pending output";
  }
  return call.hasError ? "error" : "completed";
}

function toolOutputHasError(output: unknown): boolean {
  const record = asRecord(output);
  return record !== null && "error" in record;
}

function stepOutputForDisplay(step: AgentFlowStep): unknown {
  if (step.kind !== "model") {
    return step.output;
  }
  const output = asRecord(step.output);
  const items = stepNewItems(step);
  if (output === null || items.length === 0) {
    return step.output;
  }

  const rest = { ...output };
  delete rest["new_items"];
  return {
    ...rest,
    sdk_items_rendered_above: items.length,
    tool_calls_rendered_above: toolCallsFromStep(step).length,
  };
}

function voiceoverButton(run: AgentFlowRun, menuKey: string): Template | "" {
  if (run.voiceover === null) {
    return "";
  }

  const isPlaying = state.playingRunId === run.run_id;
  const menuOpen = state.voiceoverMenuKey === menuKey;
  return html`
    <span
      class="voiceover-control"
      @click=${(event: MouseEvent) => {
        event.stopPropagation();
      }}
    >
      <button
        class=${isPlaying ? "voiceover-button playing" : "voiceover-button"}
        type="button"
        title=${voiceoverTitle(run)}
        @click=${(event: MouseEvent) => {
          event.preventDefault();
          event.stopPropagation();
          toggleVoiceover(run);
        }}
      >
        <span class="voiceover-icon">${isPlaying ? "Pause" : "Play"}</span>
        <span class="voiceover-meta">${formatDuration(run.voiceover.duration_ms)}</span>
      </button>
      <button
        class=${menuOpen ? "voiceover-menu-button open" : "voiceover-menu-button"}
        type="button"
        aria-haspopup="menu"
        aria-expanded=${menuOpen ? "true" : "false"}
        title="Voiceover actions"
        @click=${(event: MouseEvent) => {
          event.preventDefault();
          event.stopPropagation();
          state.voiceoverMenuKey = menuOpen ? null : menuKey;
          state.retryMenuRunId = null;
          render();
        }}
      >
        v
      </button>
      ${menuOpen
        ? html`
            <div class="voiceover-menu-popover" role="menu">
              <a
                class="voiceover-download-action"
                role="menuitem"
                href=${run.voiceover.url}
                download=${voiceoverDownloadName(run)}
                @click=${(event: MouseEvent) => {
                  event.stopPropagation();
                  state.voiceoverMenuKey = null;
                  render();
                }}
              >
                Download WAV
              </a>
            </div>
          `
        : ""}
    </span>
  `;
}

function toggleVoiceover(run: AgentFlowRun): void {
  if (run.voiceover === null) {
    return;
  }

  if (state.playingRunId === run.run_id && activeVoiceover !== null) {
    activeVoiceover.pause();
    clearActiveVoiceover();
    render();
    return;
  }

  state.voiceoverMenuKey = null;
  activeVoiceover?.pause();
  const audio = new Audio(run.voiceover.url);
  activeVoiceover = audio;
  state.playingRunId = run.run_id;
  audio.addEventListener("ended", () => {
    if (activeVoiceover === audio) {
      clearActiveVoiceover();
      render();
    }
  });
  audio.addEventListener("error", () => {
    if (activeVoiceover === audio) {
      clearActiveVoiceover();
      render();
    }
  });
  void audio.play().catch(() => {
    if (activeVoiceover === audio) {
      clearActiveVoiceover();
      render();
    }
  });
  render();
}

function clearActiveVoiceover(): void {
  activeVoiceover = null;
  state.playingRunId = null;
}

function statusControl(run: AgentFlowRun): Template {
  if (run.status !== "failed") {
    return html`<span class=${statusChipClass(run.status)}>${run.status}</span>`;
  }

  const menuOpen = state.retryMenuRunId === run.run_id;
  const retrying = state.retryingRunIds.has(run.run_id);
  const retryError = state.retryErrors.get(run.run_id);
  return html`
    <span
      class="status-menu"
      @click=${(event: MouseEvent) => {
        event.stopPropagation();
      }}
    >
      <button
        class=${retrying ? "chip failed status-button retrying" : "chip failed status-button"}
        type="button"
        aria-haspopup="menu"
        aria-expanded=${menuOpen ? "true" : "false"}
        title="Open failed generation actions"
        @click=${(event: MouseEvent) => {
          event.preventDefault();
          event.stopPropagation();
          state.voiceoverMenuKey = null;
          state.retryMenuRunId = menuOpen ? null : run.run_id;
          render();
        }}
      >
        ${retrying ? "retrying" : "failed"}
      </button>
      ${menuOpen
        ? html`
            <div class="status-menu-popover" role="menu">
              <button
                class="retry-action"
                type="button"
                role="menuitem"
                .disabled=${retrying}
                @click=${(event: MouseEvent) => {
                  event.preventDefault();
                  event.stopPropagation();
                  void retryRun(run);
                }}
              >
                ${retrying ? "Retrying..." : "Retry generation"}
              </button>
              ${retryError ? html`<div class="retry-error">${retryError}</div>` : ""}
            </div>
          `
        : ""}
    </span>
  `;
}

async function retryRun(run: AgentFlowRun): Promise<void> {
  if (run.status !== "failed" || state.retryingRunIds.has(run.run_id)) {
    return;
  }

  state.retryMenuRunId = null;
  state.retryErrors.delete(run.run_id);
  state.retryingRunIds.add(run.run_id);
  render();

  try {
    const response = await postApi<NarrationResponse>(
      `/api/playthrough/runs/${encodeURIComponent(run.run_id)}/retry`,
    );
    state.selectedRunId = response.run_id ?? state.selectedRunId;
    await refreshAll();
  } catch (error: unknown) {
    state.retryErrors.set(run.run_id, errorMessage(error));
    state.retryMenuRunId = run.run_id;
  } finally {
    state.retryingRunIds.delete(run.run_id);
    render();
  }
}

function summarizeRag(output: unknown): RagSummary {
  const outputRecord = asRecord(output);
  const result = asRecord(outputRecord?.["result"]);
  const hits = asRecords(result?.["hits"]);
  return {
    skipped: Boolean(outputRecord?.["skipped"] ?? false),
    hit_count: hits.length,
    top_hits: hits.map((hit) => ({
      document_id: hit["document_id"],
      chunk_index: hit["chunk_index"],
      title: hit["title"],
      score: hit["hybrid_score"] ?? hit["score"] ?? hit["distance"],
      text: inlineText(hit["text"] ?? hit["augmented_text"]),
    })),
  };
}

function eventList(
  events: readonly GameplayEvent[],
  newStartIndex: number,
  keyPrefix: string,
): Template {
  if (events.length === 0) {
    return html`
      <div class="event-list">
        <div class="event-row">No new events recorded.</div>
      </div>
    `;
  }

  return html`
    <div class="event-list">
      ${events.map((event, index) => {
        const oneBased = newStartIndex + index;
        const payload = event.payload ?? {};
        const key = eventKey(keyPrefix, oneBased, event);
        return html`
          <details
            class="event-row new"
            data-event-key=${key}
            .open=${isEventExpanded(key)}
            @click=${(mouseEvent: MouseEvent) => {
              mouseEvent.stopPropagation();
            }}
            @toggle=${(toggleEvent: ToggleEvent) => {
              rememberEventOpenState(toggleEvent, key);
            }}
          >
            <summary>
              <strong>${oneBased}. ${event.type}</strong>
              <span>${eventLabel(event, payload)}</span>
            </summary>
            <div class="event-detail">
              <dl>
                <div>
                  <dt>Search</dt>
                  <dd>${event.search_text}</dd>
                </div>
                <div>
                  <dt>Payload</dt>
                  <dd><pre>${formatPayload(payload)}</pre></dd>
                </div>
              </dl>
            </div>
          </details>
        `;
      })}
    </div>
  `;
}

function rawEventList(events: readonly AgentFlowEvent[], keyPrefix: string): Template {
  if (events.length === 0) {
    return html`
      <div class="event-list">
        <div class="event-row">No buffered events.</div>
      </div>
    `;
  }

  return html`
    <div class="event-list">
      ${events.map((event) => {
        const payload = asRecord(event.payload) ?? {};
        const key = rawEventKey(keyPrefix, event);
        return html`
          <details
            class="event-row buffered"
            data-event-key=${key}
            .open=${isEventExpanded(key)}
            @click=${(mouseEvent: MouseEvent) => {
              mouseEvent.stopPropagation();
            }}
            @toggle=${(toggleEvent: ToggleEvent) => {
              rememberEventOpenState(toggleEvent, key);
            }}
          >
            <summary>
              <strong>${event.row_id}. ${event.event_type}</strong>
              <span>${rawEventLabel(event, payload)}</span>
            </summary>
            <div class="event-detail">
              <dl>
                <div>
                  <dt>Search</dt>
                  <dd>${event.search_text}</dd>
                </div>
                <div>
                  <dt>Payload</dt>
                  <dd><pre>${formatPayload(payload)}</pre></dd>
                </div>
              </dl>
            </div>
          </details>
        `;
      })}
    </div>
  `;
}

function handleBatchHeaderClick(event: MouseEvent, run: AgentFlowRun, key: string): void {
  event.preventDefault();
  event.stopPropagation();
  toggleBatch(key, run.status);
  void selectRun(run.run_id);
}

function handleRunKeydown(event: KeyboardEvent, runId: string): void {
  if (event.key !== "Enter" && event.key !== " ") {
    return;
  }
  event.preventDefault();
  void selectRun(runId);
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return (
    target.isContentEditable ||
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLSelectElement
  );
}

function handleDocumentKeydown(event: KeyboardEvent): void {
  if (
    event.key.toLowerCase() !== "r" ||
    event.altKey ||
    event.ctrlKey ||
    event.metaKey ||
    event.shiftKey ||
    isEditableTarget(event.target)
  ) {
    return;
  }

  event.preventDefault();
  nodes.refresh.click();
}

function toggleBatch(key: string, status: FlowRunStatus): void {
  const wasExpanded = isBatchExpanded(key, status);
  state.expandedBatches.delete(key);
  state.collapsedBatches.delete(key);
  if (wasExpanded) {
    state.collapsedBatches.add(key);
  } else {
    state.expandedBatches.add(key);
  }
}

function rememberEventOpenState(event: ToggleEvent, key: string): void {
  if (!(event.target instanceof HTMLDetailsElement)) {
    return;
  }
  if (event.target.open) {
    state.collapsedEvents.delete(key);
  } else {
    state.collapsedEvents.add(key);
  }
}

function requestEvents(run: AgentFlowRun): GameplayEvent[] {
  return run.request.events;
}

function newEvents(run: AgentFlowRun): GameplayEvent[] {
  return requestEvents(run).slice(Math.max(0, run.new_event_start_index - 1));
}

function runTitle(run: AgentFlowRun): string {
  const events = requestEvents(run);
  const firstNew = events[Math.max(0, run.new_event_start_index - 1)];
  return firstNew ? `${firstNew.type}: ${firstNew.search_text}` : run.run_id;
}

function newEventCount(run: AgentFlowRun): number {
  return Math.max(0, requestEvents(run).length - run.new_event_start_index + 1);
}

function bufferedEvents(): AgentFlowEvent[] {
  const events = chronologicalEvents(state.events);
  if (events.length === 0) {
    return [];
  }
  const latestBatchedRowId = latestBatchedEventRowId(events);
  return events.filter((event) => event.row_id > latestBatchedRowId);
}

function chronologicalEvents(events: readonly AgentFlowEvent[]): AgentFlowEvent[] {
  return [...events].sort((left, right) => left.row_id - right.row_id);
}

function latestBatchedEventRowId(events: readonly AgentFlowEvent[]): number {
  if (state.runs.length === 0) {
    return 0;
  }

  const runsByNewest = [...state.runs].sort(
    (left, right) => Date.parse(right.created_at) - Date.parse(left.created_at),
  );
  for (const run of runsByNewest) {
    const rowId = lastNewEventRowId(run, events);
    if (rowId !== null) {
      return rowId;
    }
  }

  return latestEventRowIdAtOrBefore(events, runsByNewest[0]?.created_at) ?? 0;
}

function lastNewEventRowId(run: AgentFlowRun, events: readonly AgentFlowEvent[]): number | null {
  const lastNewEvent = newEvents(run).at(-1);
  if (lastNewEvent === undefined) {
    return null;
  }

  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];
    if (event !== undefined && sameGameplayEvent(event, lastNewEvent)) {
      return event.row_id;
    }
  }
  return null;
}

function sameGameplayEvent(rawEvent: AgentFlowEvent, gameplayEvent: GameplayEvent): boolean {
  return (
    rawEvent.event_type === gameplayEvent.type &&
    rawEvent.search_text === gameplayEvent.search_text &&
    sameTimestamp(rawEvent.time, gameplayEvent.time)
  );
}

function sameTimestamp(left: string, right: string): boolean {
  const leftMs = Date.parse(left);
  const rightMs = Date.parse(right);
  if (Number.isFinite(leftMs) && Number.isFinite(rightMs)) {
    return leftMs === rightMs;
  }
  return left === right;
}

function maxEventRowId(events: readonly AgentFlowEvent[]): number {
  return Math.max(0, ...events.map((event) => event.row_id));
}

function latestEventRowIdAtOrBefore(
  events: readonly AgentFlowEvent[],
  timestamp: string | undefined,
): number | null {
  if (timestamp === undefined) {
    return maxEventRowId(events);
  }
  const timestampMs = Date.parse(timestamp);
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];
    if (event !== undefined && Date.parse(event.time) <= timestampMs) {
      return event.row_id;
    }
  }
  return null;
}

function eventLabel(event: GameplayEvent, payload: Record<string, unknown>): string {
  return inlineText(
    payload["description"] ?? payload["title"] ?? payload["new_location"] ?? event.search_text,
  );
}

function rawEventLabel(event: AgentFlowEvent, payload: Record<string, unknown>): string {
  return inlineText(
    payload["description"] ?? payload["title"] ?? payload["new_location"] ?? event.search_text,
  );
}

function eventKey(prefix: string, oneBasedIndex: number, event: GameplayEvent): string {
  return `${prefix}:${oneBasedIndex}:${event.type}:${event.search_text}`;
}

function rawEventKey(prefix: string, event: AgentFlowEvent): string {
  return `${prefix}:${event.row_id}:${event.event_type}:${event.search_text}`;
}

function clearExpansionState(): void {
  state.collapsedEvents.clear();
  state.expandedBatches.clear();
  state.collapsedBatches.clear();
  state.voiceoverMenuKey = null;
  state.retryMenuRunId = null;
  state.retryErrors.clear();
}

function isBatchExpanded(key: string, status: FlowRunStatus): boolean {
  if (state.expandedBatches.has(key)) {
    return true;
  }
  if (state.collapsedBatches.has(key)) {
    return false;
  }
  return status !== "completed";
}

function isEventExpanded(key: string): boolean {
  return !state.collapsedEvents.has(key);
}

function importantStep(step: AgentFlowStep): boolean {
  return step.kind === "selector" || step.kind === "rag" || step.kind === "model";
}

function sessionItemClass(session: AgentFlowSessionSummary): string {
  return `session-item ${session.session_id === state.selectedSessionId ? "active" : ""}`;
}

function runCardClass(run: AgentFlowRun, batchKey: string): string {
  return [
    "run-card",
    run.run_id === state.selectedRunId ? "active" : "",
    isBatchExpanded(batchKey, run.status) ? "" : "collapsed",
  ]
    .filter(Boolean)
    .join(" ");
}

function statusChipClass(status: FlowRunStatus): string {
  return `chip ${status}`;
}

function formatPayload(value: unknown): string {
  if (typeof value === "string") {
    return value;
  }
  return JSON.stringify(value, null, 2);
}

function inlineText(value: unknown): string {
  if (value === null || value === undefined) {
    return "";
  }
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number" || typeof value === "boolean" || typeof value === "bigint") {
    return String(value);
  }
  return formatPayload(value);
}

function voiceoverTitle(run: AgentFlowRun): string {
  if (run.voiceover === null) {
    return "No generated voiceover";
  }
  return `Play generated voiceover (${formatDuration(run.voiceover.duration_ms)})`;
}

function voiceoverDownloadName(run: AgentFlowRun): string {
  return `narraitor-${run.run_id}.wav`;
}

function formatDuration(durationMs: number): string {
  const totalSeconds = Math.max(1, Math.round(durationMs / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return minutes === 0 ? `${seconds}s` : `${minutes}:${seconds.toString().padStart(2, "0")}`;
}

function formatTime(value: string | null | undefined): string {
  if (!value) {
    return "None";
  }
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    month: "short",
    day: "numeric",
  }).format(new Date(value));
}

function empty(text: string): Template {
  return html`<div class="empty-state">${text}</div>`;
}

function renderLoadError(error: unknown): void {
  renderView(nodes.runs, empty(`Could not load flow data: ${errorMessage(error)}`));
}

function renderRenderError(error: unknown): void {
  console.error(error);
  nodes.runs.replaceChildren(
    textElement("Could not render flow UI. Check the browser console for details."),
  );
}

function renderView(target: HTMLElement, view: Template): void {
  renderTemplate(target, view as unknown as Node);
}

function textElement(text: string): HTMLDivElement {
  const item = document.createElement("div");
  item.className = "empty-state";
  item.textContent = text;
  return item;
}

function requiredElement<T extends Element>(selector: string, constructor: { new (): T }): T {
  const element = document.querySelector(selector);
  if (!(element instanceof constructor)) {
    throw new Error(`Missing required UI element: ${selector}`);
  }
  return element;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function asRecords(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.filter(isRecord) : [];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return asRecord(value) !== null;
}

function recordValue(value: unknown, key: string): unknown {
  return asRecord(value)?.[key];
}

function jsonish(value: unknown): unknown {
  if (typeof value !== "string") {
    return value;
  }
  try {
    return JSON.parse(value) as unknown;
  } catch {
    return value;
  }
}

function numberValue(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function updateRefreshControls(): void {
  nodes.refresh.classList.toggle("refreshing", refreshInFlight);
  nodes.refresh.title = refreshInFlight ? "Refreshing (R)" : "Refresh now (R)";
  nodes.refresh.setAttribute("aria-label", refreshInFlight ? "Refreshing (R)" : "Refresh now (R)");
  nodes.autoRefresh.classList.toggle("auto-on", state.autoRefresh);
  nodes.autoRefresh.setAttribute("aria-pressed", String(state.autoRefresh));
  nodes.autoRefresh.title = state.autoRefresh
    ? "Auto-refresh on. Click to pause."
    : "Auto-refresh paused. Click to resume.";
}

function updateSidebarVisibility(): void {
  nodes.shell.classList.toggle("sidebar-hidden", state.sidebarHidden);
  nodes.sidebar.setAttribute("aria-hidden", String(state.sidebarHidden));
  nodes.sidebar.toggleAttribute("inert", state.sidebarHidden);
  nodes.sidebarToggle.classList.toggle("sidebar-hidden", state.sidebarHidden);
  nodes.sidebarToggle.setAttribute("aria-expanded", String(!state.sidebarHidden));
  nodes.sidebarToggle.title = state.sidebarHidden ? "Show sessions" : "Hide sessions";
}

function restorePaneWidth(): void {
  const stored = Number(localStorage.getItem(PANE_WIDTH_STORAGE_KEY));
  if (Number.isFinite(stored) && stored > 0) {
    setRunsPaneWidth(stored, false);
  }
}

function currentRunsPaneWidth(): number {
  return nodes.runs.getBoundingClientRect().width;
}

function setRunsPaneWidth(width: number, persist: boolean): void {
  const nextWidth = clampRunsPaneWidth(width);
  nodes.contentGrid.style.setProperty("--runs-pane-width", `${Math.round(nextWidth)}px`);
  if (persist) {
    localStorage.setItem(PANE_WIDTH_STORAGE_KEY, String(Math.round(nextWidth)));
  }
}

function clampRunsPaneWidth(width: number): number {
  const grid = nodes.contentGrid.getBoundingClientRect();
  const resizer = nodes.paneResizer.getBoundingClientRect();
  const resizerWidth = resizer.width || 10;
  const available = grid.width - resizerWidth;
  const maxWidth = Math.max(MIN_TIMELINE_PANE_WIDTH, available - MIN_INSPECTOR_PANE_WIDTH);
  return Math.min(Math.max(width, MIN_TIMELINE_PANE_WIDTH), maxWidth);
}

function resizePanesToPointer(event: PointerEvent, persist: boolean): void {
  const grid = nodes.contentGrid.getBoundingClientRect();
  setRunsPaneWidth(event.clientX - grid.left, persist);
}

function startPaneResize(event: PointerEvent): void {
  if (event.button !== 0) {
    return;
  }
  event.preventDefault();
  paneResizeActive = true;
  nodes.paneResizer.setPointerCapture(event.pointerId);
  document.body.classList.add("resizing-panes");
  resizePanesToPointer(event, true);
}

function movePaneResize(event: PointerEvent): void {
  if (!paneResizeActive) {
    return;
  }
  event.preventDefault();
  resizePanesToPointer(event, true);
}

function finishPaneResize(event: PointerEvent): void {
  if (!paneResizeActive) {
    return;
  }
  paneResizeActive = false;
  if (nodes.paneResizer.hasPointerCapture(event.pointerId)) {
    nodes.paneResizer.releasePointerCapture(event.pointerId);
  }
  document.body.classList.remove("resizing-panes");
}

function resetPaneWidth(): void {
  nodes.contentGrid.style.removeProperty("--runs-pane-width");
  localStorage.removeItem(PANE_WIDTH_STORAGE_KEY);
}

function handlePaneResizerKeydown(event: KeyboardEvent): void {
  if (event.key === "ArrowLeft") {
    event.preventDefault();
    setRunsPaneWidth(currentRunsPaneWidth() - PANE_RESIZE_STEP, true);
  } else if (event.key === "ArrowRight") {
    event.preventDefault();
    setRunsPaneWidth(currentRunsPaneWidth() + PANE_RESIZE_STEP, true);
  } else if (event.key === "Home") {
    event.preventDefault();
    setRunsPaneWidth(MIN_TIMELINE_PANE_WIDTH, true);
  } else if (event.key === "End") {
    event.preventDefault();
    setRunsPaneWidth(Number.MAX_SAFE_INTEGER, true);
  } else if (event.key === "Escape") {
    event.preventDefault();
    resetPaneWidth();
  }
}

nodes.refresh.addEventListener("click", () => {
  void refreshAll();
});
nodes.autoRefresh.addEventListener("click", () => {
  state.autoRefresh = !state.autoRefresh;
  updateRefreshControls();
});
nodes.sidebarToggle.addEventListener("click", () => {
  state.sidebarHidden = !state.sidebarHidden;
  localStorage.setItem(SIDEBAR_HIDDEN_STORAGE_KEY, String(state.sidebarHidden));
  updateSidebarVisibility();
});
nodes.sessionFilter.addEventListener("input", renderSessions);
nodes.closeInspector.addEventListener("click", () => {
  state.inspectorHidden = !state.inspectorHidden;
  render();
});
nodes.paneResizer.addEventListener("pointerdown", startPaneResize);
document.addEventListener("pointermove", movePaneResize);
document.addEventListener("pointerup", finishPaneResize);
document.addEventListener("pointercancel", finishPaneResize);
document.addEventListener("keydown", handleDocumentKeydown);
nodes.paneResizer.addEventListener("dblclick", resetPaneWidth);
nodes.paneResizer.addEventListener("keydown", handlePaneResizerKeydown);

setInterval(() => {
  if (state.autoRefresh) {
    void refreshAll();
  }
}, 5000);

void refreshAll({ keepSelection: false });
