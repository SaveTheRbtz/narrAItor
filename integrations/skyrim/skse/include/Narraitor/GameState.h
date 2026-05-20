#pragma once

#include <string>

namespace Narraitor {

std::string NameOrUnknown(RE::TESForm* form);
std::string FormName(RE::FormID formId);
std::string ObjectName(RE::TESObjectREFR* object);
std::string LocationName(RE::BGSLocation* location);
std::string CurrentPlayerLocationName();
std::string CurrentGameTimeOfDay();
bool IsPlayer(RE::TESObjectREFR* object);

}  // namespace Narraitor
