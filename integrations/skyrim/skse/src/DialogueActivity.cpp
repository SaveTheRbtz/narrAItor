#include "Narraitor/DialogueActivity.h"

#include <atomic>
#include <chrono>

namespace Narraitor {

namespace {

constexpr auto kRecentDialogueGrace = std::chrono::seconds(3);
constexpr auto kRecentMenuTopicTailGrace = std::chrono::seconds(5);

std::atomic_bool dialogueMenuOpenState{false};
std::atomic_bool menuTopicActiveState{false};
std::atomic_bool npcSubtitleVisibleState{false};
std::atomic_uint64_t lastMenuTopicTailMs{0};
std::atomic_uint64_t lastNpcDialogueMs{0};

std::uint64_t NowMs() {
    return static_cast<std::uint64_t>(std::chrono::duration_cast<std::chrono::milliseconds>(
                                          std::chrono::steady_clock::now().time_since_epoch())
                                          .count());
}

std::uint64_t RecentDialogueGraceMs() {
    return static_cast<std::uint64_t>(
        std::chrono::duration_cast<std::chrono::milliseconds>(kRecentDialogueGrace).count());
}

std::uint64_t RecentMenuTopicTailGraceMs() {
    return static_cast<std::uint64_t>(
        std::chrono::duration_cast<std::chrono::milliseconds>(kRecentMenuTopicTailGrace).count());
}

std::uint64_t QuietMs(std::uint64_t lastSeenMs, std::uint64_t nowMs) {
    return lastSeenMs == 0 || lastSeenMs > nowMs ? 0 : nowMs - lastSeenMs;
}

bool IsRecent(std::uint64_t lastSeenMs, std::uint64_t nowMs, std::uint64_t graceMs) {
    return lastSeenMs != 0 && lastSeenMs <= nowMs && QuietMs(lastSeenMs, nowMs) < graceMs;
}

}  // namespace

bool DialogueActivityState::BlocksNarration() const {
    return dialogueMenuOpen || menuTopicActive || recentMenuTopicTail || npcSubtitleVisible ||
           recentNpcDialogue;
}

std::string DialogueActivityState::BlockReason() const {
    if (dialogueMenuOpen) {
        return "dialogue_menu_open";
    }
    if (menuTopicActive) {
        return "menu_topic_active";
    }
    if (recentMenuTopicTail) {
        return "recent_menu_topic_tail";
    }
    if (npcSubtitleVisible) {
        return "npc_subtitle_visible";
    }
    if (recentNpcDialogue) {
        return "recent_npc_dialogue";
    }
    return "none";
}

void UpdateDialogueActivity(
    bool dialogueMenuOpen,
    bool menuTopicActive,
    bool menuTopicTailChanged,
    bool npcSubtitleVisible) {
    dialogueMenuOpenState.store(dialogueMenuOpen, std::memory_order_relaxed);
    menuTopicActiveState.store(menuTopicActive, std::memory_order_relaxed);
    npcSubtitleVisibleState.store(npcSubtitleVisible, std::memory_order_relaxed);
    if (menuTopicTailChanged) {
        lastMenuTopicTailMs.store(NowMs(), std::memory_order_relaxed);
    }
    if (npcSubtitleVisible) {
        lastNpcDialogueMs.store(NowMs(), std::memory_order_relaxed);
    }
}

DialogueActivityState CurrentDialogueActivity() {
    const auto now = NowMs();
    const auto lastMenuTopicTail = lastMenuTopicTailMs.load(std::memory_order_relaxed);
    const auto lastDialogue = lastNpcDialogueMs.load(std::memory_order_relaxed);
    const auto menuTopicTailQuietMs = QuietMs(lastMenuTopicTail, now);
    const auto dialogueQuietMs = QuietMs(lastDialogue, now);

    return DialogueActivityState{
        .dialogueMenuOpen = dialogueMenuOpenState.load(std::memory_order_relaxed),
        .menuTopicActive = menuTopicActiveState.load(std::memory_order_relaxed),
        .recentMenuTopicTail = IsRecent(lastMenuTopicTail, now, RecentMenuTopicTailGraceMs()),
        .npcSubtitleVisible = npcSubtitleVisibleState.load(std::memory_order_relaxed),
        .recentNpcDialogue = IsRecent(lastDialogue, now, RecentDialogueGraceMs()),
        .menuTopicTailQuietMs = menuTopicTailQuietMs,
        .npcDialogueQuietMs = dialogueQuietMs,
    };
}

}  // namespace Narraitor
