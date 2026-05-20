#include "Narraitor/EventSinks.h"
#include "Narraitor/DialogueCapture.h"
#include "Narraitor/Runtime.h"

#include <spdlog/sinks/basic_file_sink.h>
#include <spdlog/sinks/msvc_sink.h>

#include <filesystem>
#include <memory>
#include <vector>

namespace {

std::filesystem::path GetLogPath() {
    if (auto logDirectory = SKSE::log::log_directory()) {
        *logDirectory /= SKSE::PluginDeclaration::GetSingleton()->GetName();
        *logDirectory += L".log";
        return *logDirectory;
    }

    return std::filesystem::temp_directory_path() / L"narrAItor.log";
}

void InitializeLogging() {
    const auto logPath = GetLogPath();

    std::vector<spdlog::sink_ptr> sinks{
        std::make_shared<spdlog::sinks::basic_file_sink_mt>(logPath.string(), true),
    };
    if (IsDebuggerPresent()) {
        sinks.push_back(std::make_shared<spdlog::sinks::msvc_sink_mt>());
    }

    auto logger = std::make_shared<spdlog::logger>("narrAItor", sinks.begin(), sinks.end());
    logger->set_level(spdlog::level::trace);
    logger->flush_on(spdlog::level::trace);
    spdlog::set_default_logger(std::move(logger));
    spdlog::set_pattern("[%Y-%m-%d %H:%M:%S.%e] [%n] [%l] [%t] [%s:%#] %v");
    SKSE::log::info(
        "narrAItor logging initialized log_file={} debugger_sink={}",
        logPath.string(),
        IsDebuggerPresent());
}

bool Configure(RE::StaticFunctionTag*, std::string sessionId, std::string saveId) {
    SKSE::log::info(
        "narrAItor papyrus_configure_received session_id={} save_id={}",
        sessionId,
        saveId);
    Narraitor::ConfigureSession(std::move(sessionId), std::move(saveId));
    return true;
}

bool SubmitEvent(
    RE::StaticFunctionTag*,
    std::string type,
    std::string searchText,
    std::string location,
    std::string gameTime) {
    if (type.empty() || searchText.empty()) {
        SKSE::log::warn(
            "narrAItor papyrus_submit_rejected event_type={} search_text_chars={} "
            "location={} game_time={} reason=empty_type_or_search_text",
            type,
            searchText.size(),
            location,
            gameTime);
        return false;
    }

    SKSE::log::info(
        "narrAItor papyrus_submit_received event_type={} search_text_chars={} "
        "location={} game_time={}",
        type,
        searchText.size(),
        location,
        gameTime);
    Narraitor::UpdateWorldContext(std::move(location), std::move(gameTime));
    Narraitor::SubmitEventToBackend(
        Narraitor::SkyrimEvent{
            .type = std::move(type),
            .searchText = std::move(searchText),
            .source = "papyrus",
            .scope = "player",
        });
    return true;
}

bool RegisterPapyrus(RE::BSScript::IVirtualMachine* vm) {
    vm->RegisterFunction("Configure", "Narraitor", Configure);
    vm->RegisterFunction("SubmitEvent", "Narraitor", SubmitEvent);
    SKSE::log::info("narrAItor papyrus_functions_registered");
    return true;
}

void OnSKSEMessage(SKSE::MessagingInterface::Message* message) {
    if (message->type == SKSE::MessagingInterface::kDataLoaded) {
        Narraitor::StartEventSubmissionWorker();
        Narraitor::RegisterEngineEventSinks();
        Narraitor::StartDialogueCapture();
        Narraitor::StartNarrationPolling();
        SKSE::log::info("narrAItor Skyrim bridge loaded");
    }
}

}  // namespace

SKSEPluginLoad(const SKSE::LoadInterface* skse) {
    SKSE::Init(skse);
    InitializeLogging();
    SKSE::GetPapyrusInterface()->Register(RegisterPapyrus);
    SKSE::GetMessagingInterface()->RegisterListener(OnSKSEMessage);
    return true;
}
