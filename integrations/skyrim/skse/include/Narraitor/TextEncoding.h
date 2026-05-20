#pragma once

#include <string>
#include <string_view>

namespace Narraitor {

unsigned int GameTextCodePage();
std::string GameTextToUtf8(std::string_view gameText);
std::string Utf8ToGameText(std::string_view utf8Text);

}  // namespace Narraitor
