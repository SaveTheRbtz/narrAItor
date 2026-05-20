#pragma once

#include "Narraitor/HttpClient.h"

#include <cstdint>
#include <filesystem>
#include <optional>
#include <string_view>

namespace Narraitor {

struct VoiceoverPlayback {
    std::filesystem::path filePath;
    std::int32_t durationMs = 0;
};

class VoiceoverPlayer {
public:
    explicit VoiceoverPlayer(HttpClient httpClient = HttpClient{});

    [[nodiscard]] std::optional<VoiceoverPlayback> DownloadAndPlay(
        std::string_view voiceoverUrl,
        std::string_view runId,
        std::uint64_t clientEventId) const;

private:
    HttpClient httpClient_;
};

}  // namespace Narraitor
