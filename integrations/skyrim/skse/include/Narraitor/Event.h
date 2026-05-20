#pragma once

#include <nlohmann/json.hpp>

#include <string>
#include <string_view>

namespace Narraitor {

struct SkyrimEvent {
    std::uint64_t clientEventId = 0;
    std::string type;
    std::string searchText;
    std::string source = "skse_cpp";
    std::string scope = "player";
    nlohmann::json payload = nlohmann::json::object();
};

struct WorldContext {
    std::string sessionId;
    std::string saveId;
    std::string location;
    std::string gameTime;
};

nlohmann::json ToJson(const SkyrimEvent& event);
std::string JsonForLog(const nlohmann::json& value);
std::string TextForLog(std::string_view value);

}  // namespace Narraitor
