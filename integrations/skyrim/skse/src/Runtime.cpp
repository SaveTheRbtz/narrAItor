#include "Narraitor/Runtime.h"

#include "Narraitor/DialogueActivity.h"
#include "Narraitor/NarratorClient.h"
#include "Narraitor/SubtitleBridge.h"
#include "Narraitor/VoiceoverPlayer.h"

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <deque>
#include <exception>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

namespace Narraitor {

namespace {

std::mutex contextMutex;
WorldContext worldContext{
    .sessionId = "default",
    .saveId = "default",
    .location = "unknown",
    .gameTime = "00:00",
};
std::atomic_uint64_t nextClientEventId{1};
std::atomic_uint64_t nextPollId{1};
std::atomic_bool narrationPollingStarted{false};
constexpr auto kNarrationPollInterval = std::chrono::seconds(30);
constexpr auto kPendingNarrationMaxAge = std::chrono::minutes(2);
constexpr std::size_t kMaxPendingEventsBeforeSession = 100;
constexpr std::size_t kMaxQueuedEvents = 1000;
constexpr std::size_t kQueuedEventWarningThreshold = 10;

bool sessionConfigured = false;
std::vector<SkyrimEvent> pendingEventsBeforeSession;

struct QueuedBackendEvent {
    WorldContext context;
    SkyrimEvent event;
};

std::mutex eventQueueMutex;
std::condition_variable eventQueueChanged;
std::deque<QueuedBackendEvent> eventQueue;
std::mutex eventSubmissionWorkerMutex;
bool eventSubmissionWorkerStarted = false;

struct PendingNarration {
    NarrationResult result;
    WorldContext context;
    std::uint64_t correlationId = 0;
    std::string source;
    std::chrono::steady_clock::time_point queuedAt;
};

std::mutex pendingNarrationMutex;
std::optional<PendingNarration> pendingNarration;

WorldContext CurrentWorldContext() {
    std::scoped_lock lock(contextMutex);
    return worldContext;
}

std::optional<WorldContext> CurrentConfiguredWorldContext() {
    std::scoped_lock lock(contextMutex);
    if (!sessionConfigured) {
        return std::nullopt;
    }
    return worldContext;
}

std::uint64_t PendingNarrationAgeMs(const PendingNarration& pending) {
    return static_cast<std::uint64_t>(std::chrono::duration_cast<std::chrono::milliseconds>(
                                          std::chrono::steady_clock::now() - pending.queuedAt)
                                          .count());
}

std::uint64_t PendingNarrationMaxAgeMs() {
    return static_cast<std::uint64_t>(
        std::chrono::duration_cast<std::chrono::milliseconds>(kPendingNarrationMaxAge).count());
}

void LogDialogueBlocked(
    std::string_view eventName,
    std::uint64_t correlationId,
    std::string_view sessionId,
    const DialogueActivityState& activity) {
    SKSE::log::info(
        "narrAItor {} correlation_id={} session_id={} reason={} "
        "dialogue_menu_open={} menu_topic_active={} npc_subtitle_visible={} "
        "recent_menu_topic_tail={} recent_npc_dialogue={} "
        "menu_topic_tail_quiet_ms={} npc_dialogue_quiet_ms={}",
        eventName,
        correlationId,
        sessionId,
        activity.BlockReason(),
        activity.dialogueMenuOpen,
        activity.menuTopicActive,
        activity.npcSubtitleVisible,
        activity.recentMenuTopicTail,
        activity.recentNpcDialogue,
        activity.menuTopicTailQuietMs,
        activity.npcDialogueQuietMs);
}

void AcknowledgeNarrationDelivery(
    const NarratorClient& client,
    const WorldContext& context,
    const NarrationResult& result,
    NarrationDeliveryStatus status,
    std::uint64_t correlationId) {
    const auto acknowledged =
        client.AcknowledgeNarration(context, result.runId, status, correlationId);
    if (!acknowledged) {
        SKSE::log::warn(
            "narrAItor narration_ack_not_recorded correlation_id={} run_id={} session_id={} "
            "status={}",
            correlationId,
            result.runId,
            context.sessionId,
            status == NarrationDeliveryStatus::Started ? "started" : "failed");
    }
}

void StorePendingNarration(
    NarrationResult result,
    std::uint64_t correlationId,
    std::string_view source,
    WorldContext context,
    const DialogueActivityState& activity) {
    std::scoped_lock lock(pendingNarrationMutex);
    pendingNarration = PendingNarration{
        .result = std::move(result),
        .context = std::move(context),
        .correlationId = correlationId,
        .source = std::string{source},
        .queuedAt = std::chrono::steady_clock::now(),
    };
    LogDialogueBlocked(
        "narration_playback_deferred",
        correlationId,
        pendingNarration->context.sessionId,
        activity);
}

void PlayNarrationResult(
    NarrationResult result,
    std::uint64_t correlationId,
    std::string_view source,
    const WorldContext& context) {
    SKSE::log::info(
        "narrAItor narration_received source={} correlation_id={} run_id={} session_id={} "
        "text_chars={} subtitle_chars={} voiceover_present={} voiceover_duration_ms={} phrase={}",
        source,
        correlationId,
        result.runId,
        context.sessionId,
        result.text.size(),
        result.subtitleText.size(),
        !result.voiceoverUrl.empty(),
        result.voiceoverDurationMs,
        TextForLog(result.subtitleText));

    auto voiceoverDurationMs = result.voiceoverDurationMs;
    const NarratorClient client;
    if (!result.voiceoverUrl.empty()) {
        SKSE::log::debug(
            "narrAItor voiceover_generated source={} correlation_id={} run_id={} "
            "url={} duration_ms={}",
            source,
            correlationId,
            result.runId,
            result.voiceoverUrl,
            result.voiceoverDurationMs);
        const VoiceoverPlayer voiceoverPlayer;
        if (const auto playback =
                voiceoverPlayer.DownloadAndPlay(result.voiceoverUrl, result.runId, correlationId)) {
            voiceoverDurationMs = playback->durationMs;
            AcknowledgeNarrationDelivery(
                client,
                context,
                result,
                NarrationDeliveryStatus::Started,
                correlationId);
        } else {
            SKSE::log::warn(
                "narrAItor narration_delivery_failed source={} correlation_id={} run_id={} "
                "session_id={} reason=voiceover_unavailable",
                source,
                correlationId,
                result.runId,
                context.sessionId);
            AcknowledgeNarrationDelivery(
                client,
                context,
                result,
                NarrationDeliveryStatus::Failed,
                correlationId);
            return;
        }
    } else {
        AcknowledgeNarrationDelivery(
            client,
            context,
            result,
            NarrationDeliveryStatus::Started,
            correlationId);
    }
    if (result.subtitleText.empty()) {
        SKSE::log::warn(
            "narrAItor narration_missing_subtitle source={} correlation_id={} run_id={} "
            "session_id={}",
            source,
            correlationId,
            result.runId,
            context.sessionId);
        return;
    }
    DisplayNarratorSubtitle(result.subtitleText, correlationId, result.runId, voiceoverDurationMs);
}

void PlayOrDeferNarrationResult(
    NarrationResult result,
    std::uint64_t correlationId,
    std::string_view source,
    WorldContext context) {
    const auto activity = CurrentDialogueActivity();
    if (activity.BlocksNarration()) {
        StorePendingNarration(
            std::move(result),
            correlationId,
            source,
            std::move(context),
            activity);
        return;
    }

    PlayNarrationResult(std::move(result), correlationId, source, context);
}

bool ProcessPendingNarration(std::uint64_t pollId) {
    std::optional<PendingNarration> ready;
    std::optional<PendingNarration> expired;
    {
        std::scoped_lock lock(pendingNarrationMutex);
        if (!pendingNarration) {
            return false;
        }

        const auto ageMs = PendingNarrationAgeMs(*pendingNarration);
        if (ageMs > PendingNarrationMaxAgeMs()) {
            expired = std::move(pendingNarration);
            pendingNarration.reset();
        } else {
            const auto activity = CurrentDialogueActivity();
            if (activity.BlocksNarration()) {
                LogDialogueBlocked(
                    "pending_narration_blocked",
                    pendingNarration->correlationId,
                    pendingNarration->context.sessionId,
                    activity);
                return true;
            }

            ready = std::move(pendingNarration);
            pendingNarration.reset();
        }
    }

    if (expired) {
        const NarratorClient client;
        SKSE::log::warn(
            "narrAItor pending_narration_expired poll_id={} correlation_id={} run_id={} "
            "session_id={} age_ms={}",
            pollId,
            expired->correlationId,
            expired->result.runId,
            expired->context.sessionId,
            PendingNarrationAgeMs(*expired));
        AcknowledgeNarrationDelivery(
            client,
            expired->context,
            expired->result,
            NarrationDeliveryStatus::Failed,
            expired->correlationId);
        return true;
    }

    if (ready) {
        SKSE::log::info(
            "narrAItor pending_narration_resumed poll_id={} correlation_id={} run_id={} "
            "session_id={} age_ms={}",
            pollId,
            ready->correlationId,
            ready->result.runId,
            ready->context.sessionId,
            PendingNarrationAgeMs(*ready));
        PlayNarrationResult(
            std::move(ready->result),
            ready->correlationId,
            ready->source,
            ready->context);
        return true;
    }

    return false;
}

void PollNarrationOnce() {
    const auto pollId = nextPollId.fetch_add(1, std::memory_order_relaxed);
    const auto context = CurrentConfiguredWorldContext();
    if (!context) {
        SKSE::log::debug(
            "narrAItor narration_poll_skipped poll_id={} reason=session_not_configured",
            pollId);
        return;
    }

    if (ProcessPendingNarration(pollId)) {
        return;
    }

    try {
        SKSE::log::debug(
            "narrAItor narration_poll_started poll_id={} session_id={} save_id={} "
            "location={} game_time={}",
            pollId,
            context->sessionId,
            context->saveId,
            context->location,
            context->gameTime);
        const NarratorClient client;
        const auto result = client.PollNarration(*context, pollId);
        if (!result) {
            SKSE::log::debug(
                "narrAItor narration_poll_completed_no_response poll_id={} session_id={}",
                pollId,
                context->sessionId);
            return;
        }
        PlayOrDeferNarrationResult(*result, pollId, "poll", *context);
    } catch (const std::exception& error) {
        SKSE::log::error(
            "narrAItor narration_poll_failed poll_id={} session_id={} error={}",
            pollId,
            context->sessionId,
            error.what());
    } catch (...) {
        SKSE::log::error(
            "narrAItor narration_poll_failed poll_id={} session_id={} error=unknown",
            pollId,
            context->sessionId);
    }
}

void SubmitQueuedEvent(QueuedBackendEvent queued) {
    try {
        SKSE::log::debug(
            "narrAItor event_worker_started client_event_id={} session_id={} event_type={}",
            queued.event.clientEventId,
            queued.context.sessionId,
            queued.event.type);

        const NarratorClient client;
        if (client.SubmitEvent(queued.context, queued.event)) {
            SKSE::log::debug(
                "narrAItor event_submitted client_event_id={} session_id={} event_type={}",
                queued.event.clientEventId,
                queued.context.sessionId,
                queued.event.type);
        }
    } catch (const std::exception& error) {
        SKSE::log::error(
            "narrAItor event_worker_failed client_event_id={} session_id={} event_type={} "
            "error={}",
            queued.event.clientEventId,
            queued.context.sessionId,
            queued.event.type,
            error.what());
    } catch (...) {
        SKSE::log::error(
            "narrAItor event_worker_failed client_event_id={} session_id={} event_type={} "
            "error=unknown",
            queued.event.clientEventId,
            queued.context.sessionId,
            queued.event.type);
    }
}

void EventSubmissionWorkerLoop() {
    SKSE::log::info(
        "narrAItor event_submission_worker_started queue_limit={} warning_threshold={}",
        kMaxQueuedEvents,
        kQueuedEventWarningThreshold);

    while (true) {
        QueuedBackendEvent queued;
        {
            std::unique_lock lock(eventQueueMutex);
            eventQueueChanged.wait(lock, [] {
                return !eventQueue.empty();
            });
            queued = std::move(eventQueue.front());
            eventQueue.pop_front();
        }
        SubmitQueuedEvent(std::move(queued));
    }
}

bool EnsureEventSubmissionWorkerStarted() {
    std::scoped_lock lock(eventSubmissionWorkerMutex);
    if (eventSubmissionWorkerStarted) {
        return true;
    }

    try {
        std::thread worker(EventSubmissionWorkerLoop);
        worker.detach();
        eventSubmissionWorkerStarted = true;
        return true;
    } catch (const std::exception& error) {
        SKSE::log::error("narrAItor event_submission_worker_start_failed error={}", error.what());
    } catch (...) {
        SKSE::log::error("narrAItor event_submission_worker_start_failed error=unknown");
    }
    return false;
}

void SubmitEventToBackendImpl(SkyrimEvent event) {
    {
        std::scoped_lock lock(contextMutex);
        if (!sessionConfigured) {
            if (pendingEventsBeforeSession.size() >= kMaxPendingEventsBeforeSession) {
                const auto& dropped = pendingEventsBeforeSession.front();
                SKSE::log::warn(
                    "narrAItor event_buffer_before_session_full dropped_event_type={} "
                    "dropped_search_text={}",
                    dropped.type,
                    TextForLog(dropped.searchText));
                pendingEventsBeforeSession.erase(pendingEventsBeforeSession.begin());
            }
            pendingEventsBeforeSession.push_back(std::move(event));
            const auto& buffered = pendingEventsBeforeSession.back();
            SKSE::log::info(
                "narrAItor event_buffered_before_session event_type={} source={} scope={} "
                "search_text={} pending_count={}",
                buffered.type,
                buffered.source,
                buffered.scope,
                TextForLog(buffered.searchText),
                pendingEventsBeforeSession.size());
            return;
        }
    }

    if (!EnsureEventSubmissionWorkerStarted()) {
        SKSE::log::warn(
            "narrAItor event_dropped client_event_id=0 event_type={} reason=worker_not_started",
            event.type);
        return;
    }

    event.clientEventId = nextClientEventId.fetch_add(1, std::memory_order_relaxed);
    if (!event.payload.is_object()) {
        auto rawPayload = std::move(event.payload);
        event.payload = nlohmann::json::object({{"raw_payload", std::move(rawPayload)}});
    }

    const auto context = CurrentWorldContext();
    const auto clientEventId = event.clientEventId;
    const auto eventType = event.type;
    const auto eventSource = event.source;
    const auto eventScope = event.scope;
    const auto searchTextLog = TextForLog(event.searchText);
    const auto payloadLog = JsonForLog(event.payload);
    const auto searchTextChars = event.searchText.size();
    std::size_t queueLength = 0;
    {
        std::scoped_lock lock(eventQueueMutex);
        if (eventQueue.size() >= kMaxQueuedEvents) {
            SKSE::log::warn(
                "narrAItor event_queue_full dropped client_event_id={} session_id={} "
                "event_type={} queue_length={} queue_limit={}",
                event.clientEventId,
                context.sessionId,
                event.type,
                eventQueue.size(),
                kMaxQueuedEvents);
            return;
        }

        eventQueue.push_back(
            QueuedBackendEvent{
                .context = context,
                .event = std::move(event),
            });
        queueLength = eventQueue.size();
    }
    eventQueueChanged.notify_one();

    SKSE::log::info(
        "narrAItor event_queued client_event_id={} session_id={} save_id={} "
        "event_type={} source={} scope={} search_text={} event_payload={} "
        "search_text_chars={} location={} game_time={} queue_length={} queue_limit={}",
        clientEventId,
        context.sessionId,
        context.saveId,
        eventType,
        eventSource,
        eventScope,
        searchTextLog,
        payloadLog,
        searchTextChars,
        context.location,
        context.gameTime,
        queueLength,
        kMaxQueuedEvents);

    if (queueLength > kQueuedEventWarningThreshold) {
        SKSE::log::warn(
            "narrAItor event_queue_depth_high queue_length={} queue_limit={} "
            "warning_threshold={}",
            queueLength,
            kMaxQueuedEvents,
            kQueuedEventWarningThreshold);
    }
}

}  // namespace

void ConfigureSession(std::string sessionId, std::string saveId) {
    if (sessionId.empty() || saveId.empty()) {
        SKSE::log::warn(
            "narrAItor session_config_ignored reason=empty_session_or_save "
            "session_id={} save_id={}",
            sessionId,
            saveId);
        return;
    }

    std::vector<SkyrimEvent> pendingEvents;
    WorldContext configuredContext;
    {
        std::scoped_lock lock(contextMutex);
        worldContext.sessionId = std::move(sessionId);
        worldContext.saveId = std::move(saveId);
        sessionConfigured = true;
        pendingEvents = std::move(pendingEventsBeforeSession);
        pendingEventsBeforeSession.clear();
        configuredContext = worldContext;
    }

    SKSE::log::info(
        "narrAItor session_configured session_id={} save_id={} pending_events_flushed={}",
        configuredContext.sessionId,
        configuredContext.saveId,
        pendingEvents.size());

    for (auto& event : pendingEvents) {
        SubmitEventToBackend(std::move(event));
    }
}

void UpdateWorldContext(std::string location, std::string gameTime) {
    std::scoped_lock lock(contextMutex);
    if (!location.empty() && location != "unknown") {
        worldContext.location = std::move(location);
    }
    if (!gameTime.empty()) {
        worldContext.gameTime = std::move(gameTime);
    }
    SKSE::log::debug(
        "narrAItor world_context_updated session_id={} save_id={} location={} game_time={}",
        worldContext.sessionId,
        worldContext.saveId,
        worldContext.location,
        worldContext.gameTime);
}

void SubmitEventToBackend(SkyrimEvent event) {
    const auto eventType = event.type;
    const auto searchTextChars = event.searchText.size();
    try {
        SubmitEventToBackendImpl(std::move(event));
    } catch (const std::exception& error) {
        SKSE::log::error(
            "narrAItor event_enqueue_failed event_type={} search_text_chars={} error={}",
            eventType,
            searchTextChars,
            error.what());
    } catch (...) {
        SKSE::log::error(
            "narrAItor event_enqueue_failed event_type={} search_text_chars={} error=unknown",
            eventType,
            searchTextChars);
    }
}

void StartEventSubmissionWorker() {
    (void) EnsureEventSubmissionWorkerStarted();
}

void StartNarrationPolling() {
    if (narrationPollingStarted.exchange(true, std::memory_order_relaxed)) {
        SKSE::log::debug("narrAItor narration_poll_loop_already_started");
        return;
    }

    SKSE::log::info(
        "narrAItor narration_poll_loop_started interval_seconds={}",
        kNarrationPollInterval.count());
    std::thread pollThread([] {
        while (true) {
            std::this_thread::sleep_for(kNarrationPollInterval);
            PollNarrationOnce();
        }
    });
    pollThread.detach();
}

}  // namespace Narraitor
