#pragma once

#include <nlohmann/json.hpp>

#ifndef NOMINMAX
#define NOMINMAX
#endif

#include <Windows.h>
#include <winhttp.h>

#include <string>
#include <string_view>

namespace Narraitor {

struct HttpResponse {
    long statusCode = 0;
    std::string body;
    DWORD errorCode = 0;
    std::string errorStage;
};

struct HttpTimeouts {
    int resolveMs = 30'000;
    int connectMs = 30'000;
    int sendMs = 30'000;
    int receiveMs = 30'000;
};

inline constexpr HttpTimeouts kDefaultHttpTimeouts{};
inline constexpr HttpTimeouts kLongPollHttpTimeouts{
    .resolveMs = 30'000,
    .connectMs = 30'000,
    .sendMs = 30'000,
    .receiveMs = 300'000,
};

class HttpClient {
public:
    explicit HttpClient(std::wstring host = L"127.0.0.1", INTERNET_PORT port = 8787);

    [[nodiscard]] HttpResponse Get(
        std::wstring_view path,
        HttpTimeouts timeouts = kDefaultHttpTimeouts) const;
    [[nodiscard]] HttpResponse PostJson(
        std::wstring_view path,
        const nlohmann::json& body,
        HttpTimeouts timeouts = kDefaultHttpTimeouts) const;

private:
    [[nodiscard]] HttpResponse Request(
        std::wstring_view method,
        std::wstring_view path,
        std::string_view body,
        std::wstring_view headers,
        HttpTimeouts timeouts) const;

    std::wstring host_;
    INTERNET_PORT port_;
};

}  // namespace Narraitor
