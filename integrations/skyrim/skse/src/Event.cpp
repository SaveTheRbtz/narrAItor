#include "Narraitor/Event.h"

namespace Narraitor {

nlohmann::json ToJson(const SkyrimEvent& event) {
    auto body = nlohmann::json{
        {"type", event.type},
        {"search_text", event.searchText},
        {"source", event.source},
        {"scope", event.scope},
        {"payload", event.payload},
    };
    return body;
}

std::string JsonForLog(const nlohmann::json& value) {
    return value.dump();
}

std::string TextForLog(std::string_view value) {
    return nlohmann::json(std::string{value}).dump();
}

}  // namespace Narraitor
