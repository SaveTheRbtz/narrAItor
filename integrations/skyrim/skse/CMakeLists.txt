cmake_minimum_required(VERSION 3.25)

project(NarraitorSkyrim VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_INTERPROCEDURAL_OPTIMIZATION_RELEASE ON)

find_package(CommonLibSSE CONFIG REQUIRED)
find_package(nlohmann_json CONFIG REQUIRED)

add_commonlibsse_plugin(
    ${PROJECT_NAME}
    SOURCES
        src/DialogueActivity.cpp
        src/DialogueCapture.cpp
        src/Event.cpp
        src/EventSinks.cpp
        src/GameState.cpp
        src/HttpClient.cpp
        src/NarratorIdentity.cpp
        src/NarratorClient.cpp
        src/Runtime.cpp
        src/SubtitleBridge.cpp
        src/TextEncoding.cpp
        src/VoiceoverPlayer.cpp
        src/plugin.cpp
)

target_include_directories(${PROJECT_NAME} PRIVATE include)
target_precompile_headers(${PROJECT_NAME} PRIVATE PCH.h)
target_link_libraries(${PROJECT_NAME} PRIVATE nlohmann_json::nlohmann_json winhttp winmm)

if(DEFINED ENV{SKYRIM_MODS_FOLDER})
    set(NARRAITOR_MOD_FOLDER "$ENV{SKYRIM_MODS_FOLDER}/narrAItor")
    add_custom_command(
        TARGET ${PROJECT_NAME}
        POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E make_directory "${NARRAITOR_MOD_FOLDER}/SKSE/Plugins"
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "$<TARGET_FILE:${PROJECT_NAME}>"
            "${NARRAITOR_MOD_FOLDER}/SKSE/Plugins/$<TARGET_FILE_NAME:${PROJECT_NAME}>"
        VERBATIM
    )
endif()
