#include "Narraitor/DialogueCapture.h"

#include "Narraitor/DialogueActivity.h"
#include "Narraitor/Event.h"
#include "Narraitor/GameState.h"
#include "Narraitor/NarratorIdentity.h"
#include "Narraitor/Runtime.h"
#include "Narraitor/TextEncoding.h"

#include <atomic>
#include <chrono>
#include <deque>
#include <thread>
#include <utility>

namespace Narraitor {

namespace {

constexpr auto kDialogueCaptureInterval = std::chrono::milliseconds(150);
constexpr auto kDialogueDedupWindow = std::chrono::seconds(12);
constexpr std::size_t kMaxSeenDialogueLines = 80;

std::atomic_bool captureStarted{false};
std::atomic_bool captureTaskQueued{false};

struct SubtitleSnapshot {
    RE::ObjectRefHandle speaker;
    std::string text;
    bool forceDisplay = false;
};

struct SeenDialogueLine {
    RE::FormID speakerFormId = 0;
    std::string text;
    std::chrono::steady_clock::time_point seenAt;
};

struct MenuTopicActivity {
    bool active = false;
    bool tailChanged = false;
};

std::deque<SeenDialogueLine> seenDialogueLines;
const RE::MenuTopicManager::Dialogue* lastPlayerChoice = nullptr;
std::string lastPlayerChoiceText;
RE::FormID lastMenuTopicTailSpeakerFormId = 0;
RE::TESTopicInfo* lastMenuTopicTailTopicInfo = nullptr;
bool lastDialogueMenuOpen = false;
bool lastMenuTopicActive = false;

bool IsMeaningfulText(std::string_view text) {
    return text.find_first_not_of(" \t\r\n") != std::string_view::npos;
}

std::vector<SubtitleSnapshot> SnapshotSubtitles(RE::SubtitleManager& subtitleManager) {
    std::vector<SubtitleSnapshot> subtitles;
    RE::BSSpinLockGuard lock(subtitleManager.lock);
    subtitles.reserve(subtitleManager.subtitles.size());
    for (const auto& subtitle : subtitleManager.subtitles) {
        if (!subtitle.subtitle.empty()) {
            subtitles.push_back(
                SubtitleSnapshot{
                    .speaker = subtitle.speaker,
                    .text = GameTextToUtf8(subtitle.subtitle.c_str()),
                    .forceDisplay = subtitle.forceDisplay,
                });
        }
    }
    return subtitles;
}

void ForgetOldDialogueLines(std::chrono::steady_clock::time_point now) {
    while (!seenDialogueLines.empty() &&
           now - seenDialogueLines.front().seenAt > kDialogueDedupWindow) {
        seenDialogueLines.pop_front();
    }
    while (seenDialogueLines.size() > kMaxSeenDialogueLines) {
        seenDialogueLines.pop_front();
    }
}

bool WasRecentlySeen(RE::FormID speakerFormId, std::string_view text) {
    for (const auto& seen : seenDialogueLines) {
        if (seen.speakerFormId == speakerFormId && seen.text == text) {
            return true;
        }
    }
    return false;
}

void RememberDialogueLine(
    RE::FormID speakerFormId,
    std::string text,
    std::chrono::steady_clock::time_point now) {
    seenDialogueLines.push_back(
        SeenDialogueLine{
            .speakerFormId = speakerFormId,
            .text = std::move(text),
            .seenAt = now,
        });
}

void SubmitDialogueLine(std::string speakerName, std::string text) {
    const auto searchText = speakerName + ": " + text;
    UpdateWorldContext(CurrentPlayerLocationName(), CurrentGameTimeOfDay());
    SubmitEventToBackend(
        SkyrimEvent{
            .type = "dialogue.line",
            .searchText = std::move(searchText),
            .source = "skse_cpp",
            .scope = "nearby",
            .payload =
                {
                    {"speaker", std::move(speakerName)},
                    {"text", std::move(text)},
                },
        });
}

bool CaptureSubtitles() {
    auto* subtitleManager = RE::SubtitleManager::GetSingleton();
    if (!subtitleManager) {
        SKSE::log::debug("narrAItor dialogue_capture_skipped reason=missing_subtitle_manager");
        return false;
    }

    const auto subtitles = SnapshotSubtitles(*subtitleManager);
    const auto now = std::chrono::steady_clock::now();
    ForgetOldDialogueLines(now);

    bool npcSubtitleVisible = false;
    for (const auto& subtitle : subtitles) {
        if (!IsMeaningfulText(subtitle.text)) {
            continue;
        }
        if (IsCassianVeyr(subtitle.speaker)) {
            SKSE::log::debug(
                "narrAItor dialogue_capture_skipped reason=cassian_subtitle text_chars={}",
                subtitle.text.size());
            continue;
        }
        npcSubtitleVisible = true;

        auto speakerRef = subtitle.speaker.get();
        auto* speaker = speakerRef ? speakerRef->As<RE::Actor>() : nullptr;
        const auto speakerFormId = speaker ? speaker->GetFormID() : 0;
        if (WasRecentlySeen(speakerFormId, subtitle.text)) {
            continue;
        }

        const auto speakerName = ObjectName(speaker);
        RememberDialogueLine(speakerFormId, subtitle.text, now);
        SKSE::log::info(
            "narrAItor dialogue_line_captured source=subtitle_manager speaker={} "
            "speaker_form_id={:x} text_chars={} force_display={}",
            speakerName,
            speakerFormId,
            subtitle.text.size(),
            subtitle.forceDisplay);
        SubmitDialogueLine(speakerName, subtitle.text);
    }
    return npcSubtitleVisible;
}

void SubmitPlayerChoice(std::string text) {
    UpdateWorldContext(CurrentPlayerLocationName(), CurrentGameTimeOfDay());
    SubmitEventToBackend(
        SkyrimEvent{
            .type = "dialogue.player_choice",
            .searchText = text,
            .source = "skse_cpp",
            .scope = "player",
            .payload =
                {
                    {"speaker", "Player"},
                    {"text", std::move(text)},
                },
        });
}

bool IsDialogueMenuOpen() {
    auto* ui = RE::UI::GetSingleton();
    return ui && ui->IsMenuOpen(RE::DialogueMenu::MENU_NAME);
}

MenuTopicActivity CurrentMenuTopicActivity(bool dialogueMenuOpen) {
    auto* manager = RE::MenuTopicManager::GetSingleton();
    if (!manager) {
        lastMenuTopicTailSpeakerFormId = 0;
        lastMenuTopicTailTopicInfo = nullptr;
        lastDialogueMenuOpen = dialogueMenuOpen;
        lastMenuTopicActive = false;
        return {};
    }

    auto speakerRef = manager->lastSpeaker.get();
    const auto speakerFormId = speakerRef ? speakerRef->GetFormID() : 0;
    auto* topicInfo = manager->lastTopicInfo;
    const auto tailPresent = speakerFormId != 0 || topicInfo;
    const auto tailIdentityChanged =
        tailPresent && (speakerFormId != lastMenuTopicTailSpeakerFormId ||
                        topicInfo != lastMenuTopicTailTopicInfo);
    const auto active =
        manager->currentTopicInfo || manager->isGreetingPlayer || manager->isSayingGoodbye;
    const auto tailBecameRelevant = tailPresent && ((lastDialogueMenuOpen && !dialogueMenuOpen) ||
                                                    (lastMenuTopicActive && !active));

    lastMenuTopicTailSpeakerFormId = speakerFormId;
    lastMenuTopicTailTopicInfo = topicInfo;
    lastDialogueMenuOpen = dialogueMenuOpen;
    lastMenuTopicActive = active;

    return MenuTopicActivity{
        .active = active,
        .tailChanged = tailIdentityChanged || tailBecameRelevant,
    };
}

}  // namespace

void CaptureSelectedDialogueChoice() {
    auto* ui = RE::UI::GetSingleton();
    if (!ui || !ui->IsMenuOpen(RE::DialogueMenu::MENU_NAME)) {
        lastPlayerChoice = nullptr;
        lastPlayerChoiceText.clear();
        return;
    }

    auto* manager = RE::MenuTopicManager::GetSingleton();
    if (!manager || !manager->lastSelectedDialogue) {
        return;
    }

    auto* choice = manager->lastSelectedDialogue;
    const auto text = GameTextToUtf8(choice->topicText.c_str());
    if (!IsMeaningfulText(text)) {
        return;
    }
    if (choice == lastPlayerChoice && text == lastPlayerChoiceText) {
        return;
    }

    lastPlayerChoice = choice;
    lastPlayerChoiceText = text;
    SKSE::log::info(
        "narrAItor dialogue_player_choice_captured source=menu_topic_manager text_chars={}",
        text.size());
    SubmitPlayerChoice(text);
}

namespace {

void CaptureDialogueOnMainThread() {
    captureTaskQueued.store(false, std::memory_order_relaxed);
    const auto dialogueMenuOpen = IsDialogueMenuOpen();
    const auto menuTopicActivity = CurrentMenuTopicActivity(dialogueMenuOpen);
    const auto npcSubtitleVisible = CaptureSubtitles();
    UpdateDialogueActivity(
        dialogueMenuOpen,
        menuTopicActivity.active,
        menuTopicActivity.tailChanged,
        npcSubtitleVisible);
    CaptureSelectedDialogueChoice();
}

void QueueDialogueCaptureTask() {
    if (captureTaskQueued.exchange(true, std::memory_order_relaxed)) {
        return;
    }

    auto* taskInterface = SKSE::GetTaskInterface();
    if (!taskInterface) {
        captureTaskQueued.store(false, std::memory_order_relaxed);
        SKSE::log::debug("narrAItor dialogue_capture_skipped reason=missing_task_interface");
        return;
    }

    taskInterface->AddTask([] {
        CaptureDialogueOnMainThread();
    });
}

}  // namespace

void StartDialogueCapture() {
    if (captureStarted.exchange(true, std::memory_order_relaxed)) {
        SKSE::log::debug("narrAItor dialogue_capture_already_started");
        return;
    }

    SKSE::log::info(
        "narrAItor dialogue_capture_started interval_ms={}",
        kDialogueCaptureInterval.count());
    std::thread captureThread([] {
        while (true) {
            std::this_thread::sleep_for(kDialogueCaptureInterval);
            QueueDialogueCaptureTask();
        }
    });
    captureThread.detach();
}

}  // namespace Narraitor
