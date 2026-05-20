#include "Narraitor/NarratorClient.h"

#include <string>

namespace Narraitor {

NarratorClient::NarratorClient(HttpClient httpClient) : httpClient_(std::move(httpClient)) {}

bool NarratorClient::SubmitEvent(const WorldContext& context, const SkyrimEvent& event) const {
    nlohmann::json body = {
        {"session_id", context.sessionId},
        {"save_id", context.saveId},
        {"location", context.location},
        {"game_time", context.gameTime},
        {"event", ToJson(event)},
    };

    const auto requestBytes = body.dump().size();
    SKSE::log::info(
        "narrAItor backend_request_start client_event_id={} session_id={} save_id={} event_type={} source={} scope={} search_text={} event_payload={} request_bytes={} search_text_chars={}",
        event.clientEventId,
        context.sessionId,
        context.saveId,
        event.type,
        event.source,
        event.scope,
        TextForLog(event.searchText),
        JsonForLog(event.payload),
        requestBytes,
        event.searchText.size());

    const auto response = httpClient_.PostJson(L"/v1/skyrim/events", body);
    if (response.statusCode == 0) {
        SKSE::log::warn(
            "narrAItor backend_request_failed client_event_id={} session_id={} event_type={} stage={} winhttp_error={}",
            event.clientEventId,
            context.sessionId,
            event.type,
            response.errorStage,
            response.errorCode);
        return false;
    }

    if (response.statusCode == 204) {
        SKSE::log::debug(
            "narrAItor backend_event_accepted client_event_id={} session_id={} event_type={} status=204",
            event.clientEventId,
            context.sessionId,
            event.type);
        return true;
    }
    SKSE::log::warn(
        "narrAItor backend_event_response_unexpected client_event_id={} session_id={} "
        "event_type={} status={} response_bytes={}",
        event.clientEventId,
        context.sessionId,
        event.type,
        response.statusCode,
        response.body.size());
    return false;
}

std::optional<NarrationResult> NarratorClient::PollNarration(
    const WorldContext& context,
    std::uint64_t pollId) const {
    nlohmann::json body = {
        {"session_id", context.sessionId},
        {"save_id", context.saveId},
        {"location", context.location},
        {"game_time", context.gameTime},
    };
    const auto requestBytes = body.dump().size();
    SKSE::log::debug(
        "narrAItor backend_poll_start poll_id={} session_id={} save_id={} location={} game_time={} "
        "request_bytes={}",
        pollId,
        context.sessionId,
        context.saveId,
        context.location,
        context.gameTime,
        requestBytes);

    const auto response =
        httpClient_.PostJson(L"/v1/skyrim/narration/poll", body, kLongPollHttpTimeouts);
    return ParseNarrationResponse(context, response, "poll", pollId);
}

bool NarratorClient::AcknowledgeNarration(
    const WorldContext& context,
    std::string_view runId,
    NarrationDeliveryStatus status,
    std::uint64_t correlationId) const {
    const auto statusText = status == NarrationDeliveryStatus::Started ? "started" : "failed";
    nlohmann::json body = {
        {"session_id", context.sessionId},
        {"save_id", context.saveId},
        {"run_id", std::string{runId}},
        {"status", statusText},
    };
    SKSE::log::debug(
        "narrAItor backend_ack_start correlation_id={} run_id={} session_id={} status={}",
        correlationId,
        runId,
        context.sessionId,
        statusText);

    const auto response = httpClient_.PostJson(L"/v1/skyrim/narration/ack", body);
    if (response.statusCode == 204) {
        SKSE::log::info(
            "narrAItor backend_ack_ok correlation_id={} run_id={} session_id={} status={}",
            correlationId,
            runId,
            context.sessionId,
            statusText);
        return true;
    }
    if (response.statusCode == 0) {
        SKSE::log::warn(
            "narrAItor backend_ack_failed correlation_id={} run_id={} session_id={} status={} "
            "stage={} winhttp_error={}",
            correlationId,
            runId,
            context.sessionId,
            statusText,
            response.errorStage,
            response.errorCode);
        return false;
    }
    SKSE::log::warn(
        "narrAItor backend_ack_unexpected correlation_id={} run_id={} session_id={} status={} "
        "http_status={} response_bytes={}",
        correlationId,
        runId,
        context.sessionId,
        statusText,
        response.statusCode,
        response.body.size());
    return false;
}

std::optional<NarrationResult> NarratorClient::ParseNarrationResponse(
    const WorldContext& context,
    const HttpResponse& response,
    std::string_view operation,
    std::uint64_t correlationId) const {
    if (response.statusCode == 0) {
        SKSE::log::warn(
            "narrAItor backend_{}_failed correlation_id={} session_id={} stage={} "
            "winhttp_error={}",
            operation,
            correlationId,
            context.sessionId,
            response.errorStage,
            response.errorCode);
        return std::nullopt;
    }

    if (response.statusCode == 204) {
        SKSE::log::debug(
            "narrAItor backend_{}_no_narration correlation_id={} session_id={} status=204",
            operation,
            correlationId,
            context.sessionId);
        return std::nullopt;
    }
    if (response.statusCode == 202) {
        SKSE::log::debug(
            "narrAItor backend_{}_in_progress correlation_id={} session_id={} status=202",
            operation,
            correlationId,
            context.sessionId);
        return std::nullopt;
    }
    if (response.statusCode != 200) {
        SKSE::log::warn(
            "narrAItor backend_{}_response_unexpected correlation_id={} session_id={} "
            "status={} response_bytes={}",
            operation,
            correlationId,
            context.sessionId,
            response.statusCode,
            response.body.size());
        return std::nullopt;
    }

    const auto parsed = nlohmann::json::parse(response.body, nullptr, false);
    if (parsed.is_discarded()) {
        SKSE::log::warn(
            "narrAItor backend_{}_response_invalid_json correlation_id={} session_id={} "
            "response_bytes={}",
            operation,
            correlationId,
            context.sessionId,
            response.body.size());
        return std::nullopt;
    }

    NarrationResult result;
    result.runId = parsed.value("run_id", "");
    result.text = parsed.value("text", "");
    result.subtitleText = parsed.value("subtitle_text", result.text);
    if (parsed.contains("voiceover")) {
        result.voiceoverUrl = parsed["voiceover"].value("url", "");
        result.voiceoverDurationMs = parsed["voiceover"].value("duration_ms", 0);
    }
    SKSE::log::info(
        "narrAItor backend_{}_response_ok correlation_id={} run_id={} session_id={} "
        "response_bytes={} text_chars={} subtitle_chars={} voiceover_present={} "
        "voiceover_duration_ms={} phrase={}",
        operation,
        correlationId,
        result.runId,
        context.sessionId,
        response.body.size(),
        result.text.size(),
        result.subtitleText.size(),
        !result.voiceoverUrl.empty(),
        result.voiceoverDurationMs,
        TextForLog(result.subtitleText));
    return result;
}

}  // namespace Narraitor
