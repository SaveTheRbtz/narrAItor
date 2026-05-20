#include "Narraitor/VoiceoverPlayer.h"

#include "Narraitor/Event.h"

#include <mmsystem.h>

#include <algorithm>
#include <chrono>
#include <cctype>
#include <filesystem>
#include <fstream>
#include <thread>
#include <utility>

namespace Narraitor {

namespace {

constexpr std::uint32_t kRiffHeaderBytes = 12;
constexpr std::uint32_t kChunkHeaderBytes = 8;
constexpr std::int32_t kMinDurationMs = 1;

std::uint16_t ReadU16(std::string_view bytes, std::size_t offset) {
    return static_cast<std::uint16_t>(
        static_cast<unsigned char>(bytes[offset]) |
        (static_cast<unsigned char>(bytes[offset + 1]) << 8));
}

std::uint32_t ReadU32(std::string_view bytes, std::size_t offset) {
    return static_cast<std::uint32_t>(
        static_cast<unsigned char>(bytes[offset]) |
        (static_cast<unsigned char>(bytes[offset + 1]) << 8) |
        (static_cast<unsigned char>(bytes[offset + 2]) << 16) |
        (static_cast<unsigned char>(bytes[offset + 3]) << 24));
}

std::optional<std::int32_t> WavDurationMs(std::string_view bytes) {
    if (bytes.size() < kRiffHeaderBytes || bytes.substr(0, 4) != "RIFF" ||
        bytes.substr(8, 4) != "WAVE") {
        return std::nullopt;
    }

    std::uint32_t byteRate = 0;
    std::uint32_t dataBytes = 0;
    std::size_t offset = kRiffHeaderBytes;
    while (offset + kChunkHeaderBytes <= bytes.size()) {
        const auto chunkId = bytes.substr(offset, 4);
        const auto chunkSize = ReadU32(bytes, offset + 4);
        const auto chunkStart = offset + kChunkHeaderBytes;
        if (chunkStart + chunkSize > bytes.size()) {
            return std::nullopt;
        }
        if (chunkId == "fmt " && chunkSize >= 16) {
            const auto audioFormat = ReadU16(bytes, chunkStart);
            if (audioFormat != 1) {
                return std::nullopt;
            }
            byteRate = ReadU32(bytes, chunkStart + 8);
        } else if (chunkId == "data") {
            dataBytes = chunkSize;
        }
        offset = chunkStart + chunkSize + (chunkSize % 2);
    }

    if (byteRate == 0 || dataBytes == 0) {
        return std::nullopt;
    }
    const auto durationMs =
        (static_cast<std::uint64_t>(dataBytes) * 1000 + byteRate - 1) / byteRate;
    return static_cast<std::int32_t>(std::max<std::uint64_t>(kMinDurationMs, durationMs));
}

std::wstring ExtractPath(std::string_view url) {
    if (url.empty()) {
        return {};
    }
    if (url[0] == '/') {
        return std::wstring{url.begin(), url.end()};
    }

    const auto scheme = url.find("://");
    if (scheme == std::string_view::npos) {
        return {};
    }
    const auto pathStart = url.find('/', scheme + 3);
    if (pathStart == std::string_view::npos) {
        return {};
    }
    const auto path = url.substr(pathStart);
    return std::wstring{path.begin(), path.end()};
}

std::string SanitizeFileStem(std::string_view runId, std::uint64_t clientEventId) {
    std::string stem;
    stem.reserve(runId.size());
    for (const auto value : runId) {
        const auto character = static_cast<unsigned char>(value);
        if (std::isalnum(character) || value == '-' || value == '_') {
            stem.push_back(value);
        } else {
            stem.push_back('_');
        }
    }
    if (stem.empty()) {
        stem = "event_" + std::to_string(clientEventId);
    }
    return stem;
}

std::optional<std::filesystem::path> VoiceoverCacheDir() {
    std::wstring buffer;
    buffer.resize(MAX_PATH);
    const auto length = GetTempPathW(static_cast<DWORD>(buffer.size()), buffer.data());
    if (length == 0 || length > buffer.size()) {
        return std::nullopt;
    }
    buffer.resize(length);

    auto directory = std::filesystem::path{buffer} / L"narrAItor" / L"voiceover";
    std::error_code error;
    std::filesystem::create_directories(directory, error);
    if (error) {
        SKSE::log::warn(
            "narrAItor voiceover_cache_failed path={} error={}",
            directory.string(),
            error.message());
        return std::nullopt;
    }
    return directory;
}

bool WriteBinaryFile(const std::filesystem::path& path, std::string_view bytes) {
    std::ofstream file(path, std::ios::binary | std::ios::trunc);
    if (!file) {
        return false;
    }
    file.write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
    return file.good();
}

bool StartWavPlayback(
    const std::filesystem::path& path,
    std::string_view runId,
    std::uint64_t clientEventId,
    std::int32_t durationMs) {
    const auto played = PlaySoundW(path.c_str(), nullptr, SND_FILENAME | SND_ASYNC | SND_NODEFAULT);
    if (!played) {
        SKSE::log::warn(
            "narrAItor voiceover_playback_failed client_event_id={} run_id={} path={} win32_error={}",
            clientEventId,
            runId,
            path.string(),
            GetLastError());
        std::error_code error;
        std::filesystem::remove(path, error);
        return false;
    }

    SKSE::log::debug(
        "narrAItor voiceover_playback_started client_event_id={} run_id={} path={} duration_ms={}",
        clientEventId,
        runId,
        path.string(),
        durationMs);
    std::thread cleanupThread([path, runId = std::string{runId}, clientEventId, durationMs] {
        std::this_thread::sleep_for(std::chrono::milliseconds{durationMs + 1'000});
        std::error_code error;
        std::filesystem::remove(path, error);
        SKSE::log::debug(
            "narrAItor voiceover_cache_removed client_event_id={} run_id={} removed_temp={} remove_error={}",
            clientEventId,
            runId,
            !error,
            error ? error.message() : "");
    });
    cleanupThread.detach();
    return true;
}

}  // namespace

VoiceoverPlayer::VoiceoverPlayer(HttpClient httpClient) : httpClient_(std::move(httpClient)) {}

std::optional<VoiceoverPlayback> VoiceoverPlayer::DownloadAndPlay(
    std::string_view voiceoverUrl,
    std::string_view runId,
    std::uint64_t clientEventId) const {
    const auto path = ExtractPath(voiceoverUrl);
    if (path.empty()) {
        SKSE::log::warn(
            "narrAItor voiceover_skipped client_event_id={} run_id={} reason=invalid_url url={}",
            clientEventId,
            runId,
            TextForLog(voiceoverUrl));
        return std::nullopt;
    }

    const auto response = httpClient_.Get(path);
    if (response.statusCode != 200) {
        SKSE::log::warn(
            "narrAItor voiceover_download_failed client_event_id={} run_id={} status={} stage={} winhttp_error={} url={}",
            clientEventId,
            runId,
            response.statusCode,
            response.errorStage,
            response.errorCode,
            TextForLog(voiceoverUrl));
        return std::nullopt;
    }

    const auto durationMs = WavDurationMs(response.body);
    if (!durationMs) {
        SKSE::log::warn(
            "narrAItor voiceover_download_failed client_event_id={} run_id={} reason=invalid_wav bytes={}",
            clientEventId,
            runId,
            response.body.size());
        return std::nullopt;
    }

    const auto cacheDir = VoiceoverCacheDir();
    if (!cacheDir) {
        return std::nullopt;
    }
    const auto filePath = *cacheDir / (SanitizeFileStem(runId, clientEventId) + ".wav");
    if (!WriteBinaryFile(filePath, response.body)) {
        SKSE::log::warn(
            "narrAItor voiceover_write_failed client_event_id={} run_id={} path={} bytes={}",
            clientEventId,
            runId,
            filePath.string(),
            response.body.size());
        return std::nullopt;
    }

    SKSE::log::info(
        "narrAItor voiceover_downloaded client_event_id={} run_id={} bytes={} duration_ms={} path={}",
        clientEventId,
        runId,
        response.body.size(),
        *durationMs,
        filePath.string());
    if (!StartWavPlayback(filePath, runId, clientEventId, *durationMs)) {
        return std::nullopt;
    }
    return VoiceoverPlayback{
        .filePath = filePath,
        .durationMs = *durationMs,
    };
}

}  // namespace Narraitor
