#include "Narraitor/EventSinks.h"

#include "Narraitor/DialogueCapture.h"
#include "Narraitor/GameState.h"
#include "Narraitor/TextEncoding.h"

#include <optional>
#include <utility>

namespace RE {

struct TESTopicInfoEvent {
    Actor* speaker;
    void* callback;
    FormID topicInfoID;
    bool stopping;

    [[nodiscard]] bool IsStarting() const {
        return !stopping;
    }
};

}  // namespace RE

namespace Narraitor {

namespace {

bool IsQuestItemInPlayerInventory(RE::TESBoundObject* item) {
    auto* player = RE::PlayerCharacter::GetSingleton();
    if (!player || !item) {
        return false;
    }

    auto inventory = player->GetInventory([item](RE::TESBoundObject& candidate) {
        return &candidate == item;
    });
    const auto found = inventory.find(item);
    if (found == inventory.end()) {
        return false;
    }

    const auto& entry = found->second.second;
    return entry && entry->IsQuestObject();
}

struct QuestInfo {
    std::string title;
    std::string editorId;
};

std::string QuestEditorId(RE::TESQuest* quest) {
    const auto* editorId = quest->GetFormEditorID();
    if (editorId && editorId[0] != '\0') {
        return editorId;
    }
    return "";
}

std::optional<QuestInfo> QuestInfoFromQuest(RE::TESQuest* quest) {
    if (!quest) {
        return std::nullopt;
    }

    const auto editorId = QuestEditorId(quest);
    const auto* displayName = quest->GetFullName();
    if (displayName && displayName[0] != '\0') {
        return QuestInfo{
            .title = GameTextToUtf8(displayName),
            .editorId = editorId,
        };
    }

    return std::nullopt;
}

std::string ObjectiveStateText(RE::QUEST_OBJECTIVE_STATE state) {
    switch (state) {
        case RE::QUEST_OBJECTIVE_STATE::kDormant:
            return "dormant";
        case RE::QUEST_OBJECTIVE_STATE::kDisplayed:
            return "displayed";
        case RE::QUEST_OBJECTIVE_STATE::kCompleted:
            return "completed";
        case RE::QUEST_OBJECTIVE_STATE::kCompletedDisplayed:
            return "completed_displayed";
        case RE::QUEST_OBJECTIVE_STATE::kFailed:
            return "failed";
        case RE::QUEST_OBJECTIVE_STATE::kFailedDisplayed:
            return "failed_displayed";
        default:
            return "changed";
    }
}

void SubmitObservedEvent(
    std::string type,
    std::string searchText,
    nlohmann::json payload,
    std::string contextLocation = "") {
    if (contextLocation.empty()) {
        contextLocation = CurrentPlayerLocationName();
    }
    UpdateWorldContext(std::move(contextLocation), CurrentGameTimeOfDay());

    SKSE::log::info(
        "narrAItor event_captured source=skse_cpp event_type={} search_text={} event_payload={} search_text_chars={} payload_fields={}",
        type,
        TextForLog(searchText),
        JsonForLog(payload),
        searchText.size(),
        payload.is_object() ? payload.size() : 0);
    SubmitEventToBackend(
        SkyrimEvent{
            .type = std::move(type),
            .searchText = std::move(searchText),
            .source = "skse_cpp",
            .scope = "player",
            .payload = std::move(payload),
        });
}

std::string CombatStateText(RE::ACTOR_COMBAT_STATE state) {
    switch (state) {
        case RE::ACTOR_COMBAT_STATE::kNone:
            return "left_combat";
        case RE::ACTOR_COMBAT_STATE::kCombat:
            return "entered_combat";
        case RE::ACTOR_COMBAT_STATE::kSearching:
            return "searching";
        default:
            return "changed";
    }
}

class EngineEventSink final :
    public RE::BSTEventSink<RE::TESActorLocationChangeEvent>,
    public RE::BSTEventSink<RE::TESCombatEvent>,
    public RE::BSTEventSink<RE::TESDeathEvent>,
    public RE::BSTEventSink<RE::TESEnterBleedoutEvent>,
    public RE::BSTEventSink<RE::ObjectiveState::Event>,
    public RE::BSTEventSink<RE::TESTopicInfoEvent>,
    public RE::BSTEventSink<RE::BooksRead::Event>,
    public RE::BSTEventSink<RE::TESContainerChangedEvent>,
    public RE::BSTEventSink<RE::TESFastTravelEndEvent>,
    public RE::BSTEventSink<RE::TESSleepStopEvent>,
    public RE::BSTEventSink<RE::TESWaitStopEvent> {
public:
    RE::BSEventNotifyControl ProcessEvent(
        const RE::TESActorLocationChangeEvent* event,
        RE::BSTEventSource<RE::TESActorLocationChangeEvent>*) override {
        if (!event || !IsPlayer(event->actor.get())) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto oldLocation = LocationName(event->oldLoc);
        const auto newLocation = LocationName(event->newLoc);
        SubmitObservedEvent(
            "world.location",
            newLocation,
            {
                {"old_location", oldLocation},
                {"new_location", newLocation},
            },
            newLocation);
        return RE::BSEventNotifyControl::kContinue;
    }

    RE::BSEventNotifyControl ProcessEvent(
        const RE::TESCombatEvent* event,
        RE::BSTEventSource<RE::TESCombatEvent>*) override {
        if (!event) {
            return RE::BSEventNotifyControl::kContinue;
        }

        auto* actor = event->actor.get();
        auto* target = event->targetActor.get();
        if (!IsPlayer(actor) && !IsPlayer(target)) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto actorName = ObjectName(actor);
        const auto targetName = ObjectName(target);
        const auto state = CombatStateText(event->newState.get());
        SubmitObservedEvent(
            "combat.state",
            actorName + " " + targetName,
            {
                {"actor", actorName},
                {"target", targetName},
                {"state", state},
            });
        return RE::BSEventNotifyControl::kContinue;
    }

    RE::BSEventNotifyControl ProcessEvent(
        const RE::TESDeathEvent* event,
        RE::BSTEventSource<RE::TESDeathEvent>*) override {
        if (!event || !event->dead) {
            return RE::BSEventNotifyControl::kContinue;
        }

        auto* dying = event->actorDying.get();
        auto* killer = event->actorKiller.get();
        if (!IsPlayer(dying) && !IsPlayer(killer)) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto dyingName = ObjectName(dying);
        const auto killerName = ObjectName(killer);
        SubmitObservedEvent(
            "actor.death",
            dyingName,
            {
                {"actor", dyingName},
                {"killer", killerName},
            });
        return RE::BSEventNotifyControl::kContinue;
    }

    RE::BSEventNotifyControl ProcessEvent(
        const RE::TESEnterBleedoutEvent* event,
        RE::BSTEventSource<RE::TESEnterBleedoutEvent>*) override {
        if (!event) {
            return RE::BSEventNotifyControl::kContinue;
        }

        auto* actor = event->actor.get();
        if (!IsPlayer(actor)) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto actorName = ObjectName(actor);
        SubmitObservedEvent(
            "actor.bleedout",
            actorName,
            {
                {"actor", actorName},
            });
        return RE::BSEventNotifyControl::kContinue;
    }

    RE::BSEventNotifyControl ProcessEvent(
        const RE::ObjectiveState::Event* event,
        RE::BSTEventSource<RE::ObjectiveState::Event>*) override {
        if (!event || !event->objective) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto objectiveText = GameTextToUtf8(event->objective->displayText.c_str());
        if (objectiveText.empty()) {
            SKSE::log::debug("narrAItor quest_objective_skipped reason=objective_text_missing");
            return RE::BSEventNotifyControl::kContinue;
        }

        if (event->newState == RE::QUEST_OBJECTIVE_STATE::kDormant ||
            event->newState == event->oldState) {
            SKSE::log::debug(
                "narrAItor quest_objective_skipped reason=uninformative_state objective={}",
                TextForLog(objectiveText));
            return RE::BSEventNotifyControl::kContinue;
        }

        auto payload = nlohmann::json{
            {"objective", objectiveText},
            {"old_state", ObjectiveStateText(event->oldState)},
            {"state", ObjectiveStateText(event->newState)},
        };
        if (const auto quest = QuestInfoFromQuest(event->objective->ownerQuest)) {
            payload["quest_title"] = quest->title;
        }
        SubmitObservedEvent("quest.objective", objectiveText, std::move(payload));
        return RE::BSEventNotifyControl::kContinue;
    }

    RE::BSEventNotifyControl ProcessEvent(
        const RE::TESTopicInfoEvent* event,
        RE::BSTEventSource<RE::TESTopicInfoEvent>*) override {
        if (event && event->IsStarting()) {
            CaptureSelectedDialogueChoice();
        }
        return RE::BSEventNotifyControl::kContinue;
    }

    RE::BSEventNotifyControl ProcessEvent(
        const RE::BooksRead::Event* event,
        RE::BSTEventSource<RE::BooksRead::Event>*) override {
        if (!event || !event->book) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto title = NameOrUnknown(event->book);
        SubmitObservedEvent(
            "book.read",
            title,
            {
                {"title", title},
                {"skill_book", event->skillBook},
            });
        return RE::BSEventNotifyControl::kContinue;
    }

    RE::BSEventNotifyControl ProcessEvent(
        const RE::TESContainerChangedEvent* event,
        RE::BSTEventSource<RE::TESContainerChangedEvent>*) override {
        if (!event || event->itemCount <= 0) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto* player = RE::PlayerCharacter::GetSingleton();
        if (!player || event->newContainer != player->GetFormID()) {
            return RE::BSEventNotifyControl::kContinue;
        }

        auto* item = RE::TESForm::LookupByID<RE::TESBoundObject>(event->baseObj);
        if (!item || item->As<RE::ScrollItem>()) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto itemName = NameOrUnknown(item);
        if (itemName == "unknown") {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto questItem = IsQuestItemInPlayerInventory(item);
        if (const auto* book = item->As<RE::TESObjectBOOK>()) {
            const auto kind = book->IsNoteScroll() ? "note" : "book";
            SubmitObservedEvent(
                std::string(kind) + ".acquired",
                itemName,
                {
                    {"item", itemName},
                    {"kind", kind},
                    {"count", event->itemCount},
                    {"quest_item", questItem},
                });
            return RE::BSEventNotifyControl::kContinue;
        }

        if (questItem) {
            SubmitObservedEvent(
                "quest_item.acquired",
                itemName,
                {
                    {"item", itemName},
                    {"kind", "quest_item"},
                    {"count", event->itemCount},
                    {"quest_item", true},
                });
        }
        return RE::BSEventNotifyControl::kContinue;
    }

    RE::BSEventNotifyControl ProcessEvent(
        const RE::TESFastTravelEndEvent* event,
        RE::BSTEventSource<RE::TESFastTravelEndEvent>*) override {
        if (!event) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto location = CurrentPlayerLocationName();
        SubmitObservedEvent(
            "world.fast_travel",
            location,
            {
                {"location", location},
                {"hours_elapsed", event->fastTravelEndHours},
            },
            location);
        return RE::BSEventNotifyControl::kContinue;
    }

    RE::BSEventNotifyControl ProcessEvent(
        const RE::TESSleepStopEvent* event,
        RE::BSTEventSource<RE::TESSleepStopEvent>*) override {
        if (!event) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto location = CurrentPlayerLocationName();
        SubmitObservedEvent(
            "time.sleep",
            location,
            {
                {"location", location},
                {"interrupted", event->interrupted},
            },
            location);
        return RE::BSEventNotifyControl::kContinue;
    }

    RE::BSEventNotifyControl ProcessEvent(
        const RE::TESWaitStopEvent* event,
        RE::BSTEventSource<RE::TESWaitStopEvent>*) override {
        if (!event) {
            return RE::BSEventNotifyControl::kContinue;
        }

        const auto location = CurrentPlayerLocationName();
        SubmitObservedEvent(
            "time.wait",
            location,
            {
                {"location", location},
                {"interrupted", event->interrupted},
            },
            location);
        return RE::BSEventNotifyControl::kContinue;
    }
};

EngineEventSink& GetEngineEventSink() {
    static EngineEventSink sink;
    return sink;
}

}  // namespace

void RegisterEngineEventSinks() {
    auto* holder = RE::ScriptEventSourceHolder::GetSingleton();
    if (!holder) {
        SKSE::log::warn(
            "Cannot register narrAItor engine event sinks: ScriptEventSourceHolder is null");
        return;
    }

    auto& sink = GetEngineEventSink();
    holder->AddEventSink<RE::TESActorLocationChangeEvent>(&sink);
    holder->AddEventSink<RE::TESCombatEvent>(&sink);
    holder->AddEventSink<RE::TESDeathEvent>(&sink);
    holder->AddEventSink<RE::TESEnterBleedoutEvent>(&sink);
    if (auto* objectiveStateSource = RE::ObjectiveState::GetEventSource()) {
        objectiveStateSource->AddEventSink(&sink);
    } else {
        SKSE::log::warn("narrAItor objective_state_event_source_missing");
    }
    holder->AddEventSink<RE::TESTopicInfoEvent>(&sink);
    holder->AddEventSink<RE::TESContainerChangedEvent>(&sink);
    holder->AddEventSink<RE::TESSleepStopEvent>(&sink);
    holder->AddEventSink<RE::TESWaitStopEvent>(&sink);
    if (auto* fastTravelSource = holder->GetEventSource<RE::TESFastTravelEndEvent>()) {
        fastTravelSource->AddEventSink(&sink);
    } else {
        SKSE::log::warn("narrAItor fast_travel_event_source_missing");
    }
    if (auto* booksRead = RE::BooksRead::GetEventSource()) {
        booksRead->AddEventSink(&sink);
    } else {
        SKSE::log::warn("narrAItor books_read_event_source_missing");
    }
    SKSE::log::info("narrAItor engine event sinks registered");
}

}  // namespace Narraitor
