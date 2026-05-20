#pragma once

#include <string_view>

namespace Narraitor {

constexpr RE::FormID kCassianVeyrRefLocalFormId = 0x803;
constexpr std::string_view kNarraitorPluginName = "narrAItor.esp";

RE::Actor* ResolveCassianVeyr();
bool IsCassianVeyr(RE::TESObjectREFR* object);
bool IsCassianVeyr(RE::ObjectRefHandle handle);

}  // namespace Narraitor
