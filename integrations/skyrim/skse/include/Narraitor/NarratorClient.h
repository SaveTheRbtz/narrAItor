#pragma once

#include "Narraitor/Event.h"
#include "Narraitor/HttpClient.h"

#include <cstdint>
#include <optional>
#include <string_view>

namespace Narraitor {

enum class NarrationDeliveryStatus {
    Started,
    Failed,
};

struct NarrationResult {
    std::string runId;
    std::string text;
    std::string subtitleText;
    std::string voiceoverUrl;
    std::int32_t voiceoverDurationMs = 0;
};

class NarratorClient {
public:
    explicit NarratorClient(HttpClient httpClient = HttpClient{});

    [[nodiscard]] bool SubmitEvent(const WorldContext& context, const SkyrimEvent& event) const;
    [[nodiscard]] std::optional<NarrationResult> PollNarration(
        const WorldContext& context,
        std::uint64_t pollId) const;
    [[nodiscard]] bool AcknowledgeNarration(
        const WorldContext& context,
        std::string_view runId,
        NarrationDeliveryStatus status,
        std::uint64_t correlationId) const;

private:
    [[nodiscard]] std::optional<NarrationResult> ParseNarrationResponse(
        const WorldContext& context,
        const HttpResponse& response,
        std::string_view operation,
        std::uint64_t correlationId) const;

    HttpClient httpClient_;
};

}  // namespace Narraitor
