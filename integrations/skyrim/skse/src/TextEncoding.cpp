#include "Narraitor/TextEncoding.h"

#include <limits>
#include <string>
#include <string_view>

namespace Narraitor {

namespace {

constexpr char kReplacementChar = '?';

int WindowsStringSize(std::size_t size) {
    if (size > static_cast<std::size_t>(std::numeric_limits<int>::max())) {
        return std::numeric_limits<int>::max();
    }
    return static_cast<int>(size);
}

std::wstring ToWide(UINT codePage, std::string_view bytes, DWORD flags = 0) {
    if (bytes.empty()) {
        return {};
    }

    const auto size = WindowsStringSize(bytes.size());
    const auto required = MultiByteToWideChar(codePage, flags, bytes.data(), size, nullptr, 0);
    if (required <= 0) {
        return {};
    }

    std::wstring wide(static_cast<std::size_t>(required), L'\0');
    const auto written =
        MultiByteToWideChar(codePage, flags, bytes.data(), size, wide.data(), required);
    if (written <= 0) {
        return {};
    }
    wide.resize(static_cast<std::size_t>(written));
    return wide;
}

std::string FromWide(
    UINT codePage,
    std::wstring_view wide,
    DWORD flags = 0,
    BOOL* usedReplacement = nullptr) {
    if (wide.empty()) {
        return {};
    }

    const char* replacement = codePage == CP_UTF8 ? nullptr : &kReplacementChar;
    const auto size = WindowsStringSize(wide.size());
    const auto required = WideCharToMultiByte(
        codePage,
        flags,
        wide.data(),
        size,
        nullptr,
        0,
        replacement,
        usedReplacement);
    if (required <= 0) {
        return {};
    }

    std::string bytes(static_cast<std::size_t>(required), '\0');
    const auto written = WideCharToMultiByte(
        codePage,
        flags,
        wide.data(),
        size,
        bytes.data(),
        required,
        replacement,
        usedReplacement);
    if (written <= 0) {
        return {};
    }
    bytes.resize(static_cast<std::size_t>(written));
    return bytes;
}

bool IsUtf8(std::string_view text) {
    return text.empty() || !ToWide(CP_UTF8, text, MB_ERR_INVALID_CHARS).empty();
}

}  // namespace

unsigned int GameTextCodePage() {
    return GetACP();
}

std::string GameTextToUtf8(std::string_view gameText) {
    if (gameText.empty()) {
        return {};
    }
    if (IsUtf8(gameText)) {
        return std::string{gameText};
    }

    const auto codePage = GameTextCodePage();
    auto utf8 = FromWide(CP_UTF8, ToWide(codePage, gameText));
    if (utf8.empty()) {
        return std::string{gameText};
    }

    SKSE::log::debug(
        "narrAItor text_encoding_converted direction=game_to_utf8 "
        "game_codepage={} input_bytes={} output_bytes={}",
        codePage,
        gameText.size(),
        utf8.size());
    return utf8;
}

std::string Utf8ToGameText(std::string_view utf8Text) {
    if (utf8Text.empty()) {
        return {};
    }

    const auto wide = ToWide(CP_UTF8, utf8Text, MB_ERR_INVALID_CHARS);
    if (wide.empty()) {
        return std::string{utf8Text};
    }

    BOOL usedReplacement = FALSE;
    const auto codePage = GameTextCodePage();
    auto gameText = FromWide(codePage, wide, WC_NO_BEST_FIT_CHARS, &usedReplacement);
    if (gameText.empty()) {
        gameText = FromWide(codePage, wide, 0, &usedReplacement);
    }
    if (gameText.empty()) {
        return std::string{utf8Text};
    }

    if (usedReplacement) {
        SKSE::log::debug(
            "narrAItor text_encoding_replaced direction=utf8_to_game "
            "game_codepage={} input_bytes={} output_bytes={}",
            codePage,
            utf8Text.size(),
            gameText.size());
    }
    return gameText;
}

}  // namespace Narraitor
