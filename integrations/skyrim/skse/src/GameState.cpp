#include "Narraitor/GameState.h"

#include "Narraitor/TextEncoding.h"

#include <cmath>
#include <iomanip>
#include <sstream>

namespace Narraitor {

std::string NameOrUnknown(RE::TESForm* form) {
    if (!form) {
        return "unknown";
    }

    const auto* name = form->GetName();
    if (name && name[0] != '\0') {
        return GameTextToUtf8(name);
    }

    return "unknown";
}

std::string FormName(RE::FormID formId) {
    return NameOrUnknown(RE::TESForm::LookupByID(formId));
}

std::string ObjectName(RE::TESObjectREFR* object) {
    if (!object) {
        return "unknown";
    }

    const auto* displayName = object->GetDisplayFullName();
    if (displayName && displayName[0] != '\0') {
        return GameTextToUtf8(displayName);
    }

    return NameOrUnknown(object);
}

std::string LocationName(RE::BGSLocation* location) {
    if (!location) {
        return "unknown";
    }

    const auto* name = location->GetFullName();
    if (name && name[0] != '\0') {
        return GameTextToUtf8(name);
    }

    return "unknown";
}

std::string CurrentPlayerLocationName() {
    auto* player = RE::PlayerCharacter::GetSingleton();
    if (!player) {
        return "unknown";
    }
    return LocationName(player->GetCurrentLocation());
}

std::string CurrentGameTimeOfDay() {
    const auto* calendar = RE::Calendar::GetSingleton();
    if (!calendar) {
        return "";
    }

    const auto hourValue = calendar->GetHour();
    if (!std::isfinite(hourValue)) {
        return "";
    }

    const auto totalMinutes = static_cast<int>(std::floor((hourValue * 60.0F) + 0.5F));
    const auto hour = ((totalMinutes / 60) % 24 + 24) % 24;
    const auto minute = ((totalMinutes % 60) + 60) % 60;

    std::ostringstream rendered;
    rendered << std::setw(2) << std::setfill('0') << hour << ":" << std::setw(2) << minute;
    return rendered.str();
}

bool IsPlayer(RE::TESObjectREFR* object) {
    const auto* player = RE::PlayerCharacter::GetSingleton();
    return player && object && object->GetFormID() == player->GetFormID();
}

}  // namespace Narraitor
