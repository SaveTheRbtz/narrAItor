#pragma once

#include "Narraitor/Event.h"

#include <string>

namespace Narraitor {

void ConfigureSession(std::string sessionId, std::string saveId);
void UpdateWorldContext(std::string location, std::string gameTime);
void StartEventSubmissionWorker();
void SubmitEventToBackend(SkyrimEvent event);
void StartNarrationPolling();

}  // namespace Narraitor
