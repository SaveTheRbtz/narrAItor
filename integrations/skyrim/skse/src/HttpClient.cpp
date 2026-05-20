#include "Narraitor/HttpClient.h"

#include <winhttp.h>

#include <utility>

namespace Narraitor {

namespace {

struct WinHttpHandle {
    HINTERNET value = nullptr;

    ~WinHttpHandle() {
        if (value != nullptr) {
            WinHttpCloseHandle(value);
        }
    }
};

HttpResponse HttpFailure(std::string stage) {
    return {
        .statusCode = 0,
        .body = {},
        .errorCode = GetLastError(),
        .errorStage = std::move(stage),
    };
}

}  // namespace

HttpClient::HttpClient(std::wstring host, INTERNET_PORT port)
    : host_(std::move(host)), port_(port) {}

HttpResponse HttpClient::Get(std::wstring_view path, HttpTimeouts timeouts) const {
    return Request(L"GET", path, {}, {}, timeouts);
}

HttpResponse HttpClient::PostJson(
    std::wstring_view path,
    const nlohmann::json& body,
    HttpTimeouts timeouts) const {
    const auto payload = body.dump();
    return Request(L"POST", path, payload, L"Content-Type: application/json\r\n", timeouts);
}

HttpResponse HttpClient::Request(
    std::wstring_view method,
    std::wstring_view path,
    std::string_view body,
    std::wstring_view headers,
    HttpTimeouts timeouts) const {
    WinHttpHandle session{
        WinHttpOpen(
            L"narrAItor-skse/0.1",
            WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,
            WINHTTP_NO_PROXY_NAME,
            WINHTTP_NO_PROXY_BYPASS,
            0),
    };
    if (session.value == nullptr) {
        return HttpFailure("WinHttpOpen");
    }
    if (!WinHttpSetTimeouts(
            session.value,
            timeouts.resolveMs,
            timeouts.connectMs,
            timeouts.sendMs,
            timeouts.receiveMs)) {
        return HttpFailure("WinHttpSetTimeouts");
    }

    WinHttpHandle connection{WinHttpConnect(session.value, host_.c_str(), port_, 0)};
    if (connection.value == nullptr) {
        return HttpFailure("WinHttpConnect");
    }

    const std::wstring methodText{method};
    const std::wstring pathText{path};
    WinHttpHandle request{
        WinHttpOpenRequest(
            connection.value,
            methodText.c_str(),
            pathText.c_str(),
            nullptr,
            WINHTTP_NO_REFERER,
            WINHTTP_DEFAULT_ACCEPT_TYPES,
            0),
    };
    if (request.value == nullptr) {
        return HttpFailure("WinHttpOpenRequest");
    }

    void* payload = body.empty() ? WINHTTP_NO_REQUEST_DATA : const_cast<char*>(body.data());
    const DWORD payloadSize = static_cast<DWORD>(body.size());
    const auto sent = WinHttpSendRequest(
        request.value,
        headers.empty() ? WINHTTP_NO_ADDITIONAL_HEADERS : headers.data(),
        static_cast<DWORD>(headers.size()),
        payload,
        payloadSize,
        payloadSize,
        0);
    if (!sent) {
        return HttpFailure("WinHttpSendRequest");
    }
    if (!WinHttpReceiveResponse(request.value, nullptr)) {
        return HttpFailure("WinHttpReceiveResponse");
    }

    DWORD statusCode = 0;
    DWORD statusSize = sizeof(statusCode);
    if (!WinHttpQueryHeaders(
            request.value,
            WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
            WINHTTP_HEADER_NAME_BY_INDEX,
            &statusCode,
            &statusSize,
            WINHTTP_NO_HEADER_INDEX)) {
        return HttpFailure("WinHttpQueryHeaders");
    }

    std::string responseBody;
    while (true) {
        DWORD available = 0;
        if (!WinHttpQueryDataAvailable(request.value, &available)) {
            return HttpFailure("WinHttpQueryDataAvailable");
        }
        if (available == 0) {
            break;
        }
        const auto oldSize = responseBody.size();
        responseBody.resize(oldSize + available);
        DWORD read = 0;
        if (!WinHttpReadData(request.value, responseBody.data() + oldSize, available, &read)) {
            return HttpFailure("WinHttpReadData");
        }
        responseBody.resize(oldSize + read);
    }

    return {.statusCode = static_cast<long>(statusCode), .body = std::move(responseBody)};
}

}  // namespace Narraitor
