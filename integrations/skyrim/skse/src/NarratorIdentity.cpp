#include "Narraitor/NarratorIdentity.h"

namespace Narraitor {

RE::Actor* ResolveCassianVeyr() {
    auto* dataHandler = RE::TESDataHandler::GetSingleton();
    if (!dataHandler) {
        SKSE::log::warn(
            "narrAItor cassian_lookup_failed reason=missing_data_handler "
            "speaker_mod={} speaker_local_form_id={:x}",
            kNarraitorPluginName,
            kCassianVeyrRefLocalFormId);
        return nullptr;
    }

    auto* speaker =
        dataHandler->LookupForm<RE::Actor>(kCassianVeyrRefLocalFormId, kNarraitorPluginName);
    if (!speaker) {
        SKSE::log::warn(
            "narrAItor cassian_lookup_failed reason=missing_cassian_ref "
            "speaker_mod={} speaker_local_form_id={:x}",
            kNarraitorPluginName,
            kCassianVeyrRefLocalFormId);
    }
    return speaker;
}

bool IsCassianVeyr(RE::TESObjectREFR* object) {
    auto* cassian = ResolveCassianVeyr();
    return object && cassian && object->GetFormID() == cassian->GetFormID();
}

bool IsCassianVeyr(RE::ObjectRefHandle handle) {
    auto object = handle.get();
    return IsCassianVeyr(object.get());
}

}  // namespace Narraitor
