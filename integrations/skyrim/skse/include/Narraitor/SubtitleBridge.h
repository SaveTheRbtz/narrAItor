#pragma once

#include <cstdint>
#include <string_view>

namespace Narraitor {

void DisplayNarratorSubtitle(
    std::string_view subtitleText,
    std::uint64_t clientEventId,
    std::string_view runId,
    std::int32_t voiceoverDurationMs);

}  // namespace Narraitor
