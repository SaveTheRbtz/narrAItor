#pragma once

#include <cstdint>
#include <string>

namespace Narraitor {

struct DialogueActivityState {
    bool dialogueMenuOpen = false;
    bool menuTopicActive = false;
    bool recentMenuTopicTail = false;
    bool npcSubtitleVisible = false;
    bool recentNpcDialogue = false;
    std::uint64_t menuTopicTailQuietMs = 0;
    std::uint64_t npcDialogueQuietMs = 0;

    [[nodiscard]] bool BlocksNarration() const;
    [[nodiscard]] std::string BlockReason() const;
};

void UpdateDialogueActivity(
    bool dialogueMenuOpen,
    bool menuTopicActive,
    bool menuTopicTailChanged,
    bool npcSubtitleVisible);

[[nodiscard]] DialogueActivityState CurrentDialogueActivity();

}  // namespace Narraitor
