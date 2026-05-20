#include "Narraitor/SubtitleBridge.h"

#include "Narraitor/NarratorIdentity.h"
#include "Narraitor/TextEncoding.h"

#include <algorithm>
#include <atomic>
#include <string>
#include <string_view>
#include <thread>
#include <utility>

namespace Narraitor {

namespace {

constexpr std::int32_t kSubtitleMinMs = 3500;
constexpr std::int32_t kSubtitleMaxMs = 15000;
constexpr std::int32_t kSubtitleMaxVoiceoverMs = 120000;
constexpr std::int32_t kSubtitleMsPerChar = 45;
constexpr std::int32_t kSubtitleVoiceoverBufferMs = 500;
constexpr std::size_t kMaxSubtitleDisplayBytes = 256;
constexpr std::string_view kSubtitleTruncationSuffix = "...";

std::atomic_uint64_t nextSubtitleSequence{1};
std::atomic_uint64_t activeSubtitleSequence{0};

struct SubtitleDisplayText {
    std::string text;
    bool truncated = false;
};

std::int32_t GetSubtitleDisplayMs(std::size_t textLength, std::int32_t voiceoverDurationMs) {
    if (voiceoverDurationMs > 0) {
        return std::clamp(
            voiceoverDurationMs + kSubtitleVoiceoverBufferMs,
            kSubtitleMinMs,
            kSubtitleMaxVoiceoverMs);
    }
    const auto estimatedMs =
        kSubtitleMinMs + static_cast<std::int32_t>(textLength) * kSubtitleMsPerChar;
    return std::clamp(estimatedMs, kSubtitleMinMs, kSubtitleMaxMs);
}

SubtitleDisplayText CopySubtitleText(std::string_view subtitleText) {
    const auto length = std::min(subtitleText.size(), kMaxSubtitleDisplayBytes);
    SubtitleDisplayText result{
        .text = std::string{subtitleText.substr(0, length)},
        .truncated = length < subtitleText.size(),
    };
    if (result.truncated) {
        result.text.append(kSubtitleTruncationSuffix);
    }
    return result;
}

struct SubtitleClearResult {
    std::size_t removed = 0;
    std::size_t remaining = 0;
};

SubtitleClearResult ClearNarratorSubtitles(
    RE::SubtitleManager& subtitleManager,
    RE::ObjectRefHandle speakerRef,
    std::string_view subtitleText,
    bool cleanupExactTextOnly) {
    SubtitleClearResult result;
    auto it = subtitleManager.subtitles.begin();
    while (it != subtitleManager.subtitles.end()) {
        const std::string_view existingText{it->subtitle.c_str(), it->subtitle.size()};
        const bool sameSpeaker = it->speaker == speakerRef;
        const bool exactText = existingText == subtitleText;
        const bool staleForcedSubtitle = it->forceDisplay;
        const bool shouldRemove =
            cleanupExactTextOnly ? exactText : (sameSpeaker || exactText || staleForcedSubtitle);

        if (shouldRemove) {
            it = subtitleManager.subtitles.erase(it);
            ++result.removed;
        } else {
            ++it;
        }
    }
    result.remaining = subtitleManager.subtitles.size();
    return result;
}

void RemoveSubtitleOnMainThread(
    RE::ObjectRefHandle speakerRef,
    std::string subtitle,
    std::uint64_t sequence,
    std::uint64_t clientEventId,
    std::string runId) {
    const auto activeSequence = activeSubtitleSequence.load(std::memory_order_relaxed);
    if (activeSequence != sequence) {
        SKSE::log::debug(
            "narrAItor subtitle_remove_skipped seq={} client_event_id={} run_id={} "
            "reason=stale_cleanup active_seq={}",
            sequence,
            clientEventId,
            runId,
            activeSequence);
        return;
    }

    auto* subtitleManager = RE::SubtitleManager::GetSingleton();
    if (!subtitleManager) {
        SKSE::log::warn(
            "narrAItor subtitle_remove_failed seq={} client_event_id={} run_id={} "
            "reason=missing_subtitle_manager",
            sequence,
            clientEventId,
            runId);
        return;
    }

    SubtitleClearResult clearResult;
    {
        RE::BSSpinLockGuard lock(subtitleManager->lock);
        clearResult = ClearNarratorSubtitles(*subtitleManager, speakerRef, subtitle, true);
    }
    if (clearResult.removed > 0) {
        subtitleManager->KillSubtitles();
    }
    activeSubtitleSequence.compare_exchange_strong(sequence, 0, std::memory_order_relaxed);
    SKSE::log::debug(
        "narrAItor subtitle_removed seq={} client_event_id={} run_id={} "
        "removed_count={} remaining_count={} manager_reset={}",
        sequence,
        clientEventId,
        runId,
        clearResult.removed,
        clearResult.remaining,
        clearResult.removed > 0);
}

void ScheduleSubtitleCleanup(
    RE::ObjectRefHandle speakerRef,
    std::string subtitle,
    std::int32_t displayMs,
    std::uint64_t sequence,
    std::uint64_t clientEventId,
    std::string runId) {
    SKSE::log::debug(
        "narrAItor subtitle_cleanup_scheduled seq={} client_event_id={} run_id={} display_ms={}",
        sequence,
        clientEventId,
        runId,
        displayMs);
    std::thread cleanupThread([speakerRef,
                               subtitle = std::move(subtitle),
                               displayMs,
                               sequence,
                               clientEventId,
                               runId = std::move(runId)]() mutable {
        std::this_thread::sleep_for(std::chrono::milliseconds(displayMs));

        auto* taskInterface = SKSE::GetTaskInterface();
        if (!taskInterface) {
            SKSE::log::warn(
                "narrAItor subtitle_cleanup_queue_failed seq={} client_event_id={} "
                "run_id={} reason=missing_task_interface",
                sequence,
                clientEventId,
                runId);
            return;
        }

        taskInterface->AddTask([speakerRef,
                                subtitle = std::move(subtitle),
                                sequence,
                                clientEventId,
                                runId = std::move(runId)]() mutable {
            RemoveSubtitleOnMainThread(
                speakerRef,
                std::move(subtitle),
                sequence,
                clientEventId,
                std::move(runId));
        });
    });
    cleanupThread.detach();
}

bool AddNarratorSubtitleOnMainThread(
    std::string subtitle,
    std::int32_t voiceoverDurationMs,
    std::uint64_t sequence,
    std::uint64_t clientEventId,
    std::string runId) {
    auto* speaker = ResolveCassianVeyr();
    if (!speaker) {
        SKSE::log::warn(
            "narrAItor subtitle_display_failed seq={} client_event_id={} run_id={} "
            "reason=missing_cassian_ref",
            sequence,
            clientEventId,
            runId);
        return false;
    }

    const auto speakerRef = speaker->CreateRefHandle();
    if (!speakerRef) {
        SKSE::log::warn(
            "narrAItor subtitle_display_failed seq={} client_event_id={} run_id={} "
            "reason=invalid_speaker_handle speaker_form_id={:x}",
            sequence,
            clientEventId,
            runId,
            speaker->GetFormID());
        return false;
    }

    RE::BSString subtitleString{std::string_view{subtitle}};
    if (subtitleString.empty()) {
        SKSE::log::warn(
            "narrAItor subtitle_display_failed seq={} client_event_id={} run_id={} "
            "reason=subtitle_copy_failed",
            sequence,
            clientEventId,
            runId);
        return false;
    }

    auto* subtitleManager = RE::SubtitleManager::GetSingleton();
    if (!subtitleManager) {
        SKSE::log::warn(
            "narrAItor subtitle_display_failed seq={} client_event_id={} run_id={} "
            "reason=missing_subtitle_manager",
            sequence,
            clientEventId,
            runId);
        return false;
    }

    const auto displayMs = GetSubtitleDisplayMs(subtitle.size(), voiceoverDurationMs);
    const std::string cleanupSubtitle = subtitle;

    subtitleManager->KillSubtitles();

    SubtitleClearResult clearResult;
    std::size_t subtitleCount = 0;
    {
        RE::BSSpinLockGuard lock(subtitleManager->lock);
        clearResult = ClearNarratorSubtitles(*subtitleManager, speakerRef, subtitle, false);
        for (auto& existingSubtitle : subtitleManager->subtitles) {
            existingSubtitle.forceDisplay = false;
        }
        subtitleManager->subtitles.push_back(
            RE::SubtitleInfo{
                .speaker = speakerRef,
                .pad04 = 0,
                .subtitle = subtitleString,
                .targetDistance = 0.0F,
                .forceDisplay = true,
            });
        subtitleCount = subtitleManager->subtitles.size();
    }
    activeSubtitleSequence.store(sequence, std::memory_order_relaxed);
    SKSE::log::debug(
        "narrAItor subtitle_displayed seq={} client_event_id={} run_id={} "
        "transport_speaker_form_id={:x} chars={} display_ms={} "
        "voiceover_duration_ms={} replaced_count={} subtitle_count={} manager_reset=true",
        sequence,
        clientEventId,
        runId,
        speaker->GetFormID(),
        subtitle.size(),
        displayMs,
        voiceoverDurationMs,
        clearResult.removed,
        subtitleCount);

    ScheduleSubtitleCleanup(
        speakerRef,
        cleanupSubtitle,
        displayMs,
        sequence,
        clientEventId,
        std::move(runId));
    return true;
}

}  // namespace

void DisplayNarratorSubtitle(
    std::string_view subtitleText,
    std::uint64_t clientEventId,
    std::string_view runIdText,
    std::int32_t voiceoverDurationMs) {
    if (subtitleText.empty()) {
        SKSE::log::debug(
            "narrAItor subtitle_skipped client_event_id={} run_id={} reason=empty_text",
            clientEventId,
            runIdText);
        return;
    }

    const auto gameText = Utf8ToGameText(subtitleText);
    if (gameText.empty()) {
        SKSE::log::debug(
            "narrAItor subtitle_skipped client_event_id={} run_id={} reason=empty_game_text",
            clientEventId,
            runIdText);
        return;
    }

    auto subtitleDisplayText = CopySubtitleText(gameText);
    auto subtitle = std::move(subtitleDisplayText.text);
    if (subtitle.empty()) {
        SKSE::log::debug(
            "narrAItor subtitle_skipped client_event_id={} run_id={} reason=empty_copy",
            clientEventId,
            runIdText);
        return;
    }

    auto runId = std::string{runIdText};
    const auto sequence = nextSubtitleSequence.fetch_add(1, std::memory_order_relaxed);
    auto* taskInterface = SKSE::GetTaskInterface();
    if (!taskInterface) {
        SKSE::log::warn(
            "narrAItor subtitle_display_direct seq={} client_event_id={} run_id={} "
            "reason=missing_task_interface",
            sequence,
            clientEventId,
            runId);
        AddNarratorSubtitleOnMainThread(
            std::move(subtitle),
            voiceoverDurationMs,
            sequence,
            clientEventId,
            std::move(runId));
        return;
    }

    SKSE::log::debug(
        "narrAItor subtitle_queued seq={} client_event_id={} run_id={} raw_utf8_bytes={} "
        "game_bytes={} display_bytes={} truncated={} game_codepage={} voiceover_duration_ms={}",
        sequence,
        clientEventId,
        runId,
        subtitleText.size(),
        gameText.size(),
        subtitle.size(),
        subtitleDisplayText.truncated,
        GameTextCodePage(),
        voiceoverDurationMs);
    taskInterface->AddTask([subtitle = std::move(subtitle),
                            voiceoverDurationMs,
                            sequence,
                            clientEventId,
                            runId = std::move(runId)]() mutable {
        AddNarratorSubtitleOnMainThread(
            std::move(subtitle),
            voiceoverDurationMs,
            sequence,
            clientEventId,
            std::move(runId));
    });
}

}  // namespace Narraitor
