Scriptname NarraitorPlayerAlias Extends ReferenceAlias

String Property SessionId Auto
String Property SaveId Auto

Event OnInit()
    ConfigureBackend("OnInit")
EndEvent

Event OnPlayerLoadGame()
    ConfigureBackend("OnPlayerLoadGame")
EndEvent

Function SubmitDialogueTranscript(String transcriptText)
    If transcriptText != ""
        LogTrace("dialogue_transcript_submit text=" + transcriptText)
        SubmitObservedEvent("dialogue_transcript", transcriptText)
    Else
        LogTrace("dialogue_transcript_skipped reason=empty_text")
    EndIf
EndFunction

Function SubmitObservedEvent(String eventType, String eventData)
    String locationName = GetLocationName()
    String gameTime = GetTimeOfDay()
    LogTrace("submit_event_start event_type=" + eventType + " location=" + locationName + " game_time=" + gameTime + " search_text=" + eventData)
    Bool submitted = Narraitor.SubmitEvent(eventType, eventData, locationName, gameTime)
    LogTrace("submit_event_result event_type=" + eventType + " native_accepted=" + BoolText(submitted))
EndFunction

Function ConfigureBackend(String hookName)
    LogTrace("configure_start hook=" + hookName)
    Bool configured = Narraitor.Configure(SessionId, SaveId)
    LogTrace("configure_result hook=" + hookName + " configured=" + BoolText(configured))
EndFunction

String Function GetLocationName()
    Actor player = GetReference() as Actor
    String locationName = "unknown"
    If player
        Location currentLocation = player.GetCurrentLocation()
        If currentLocation
            locationName = currentLocation.GetName()
        Else
            LogTrace("location_lookup_missing_current_location")
        EndIf
    Else
        LogTrace("location_lookup_missing_player_ref")
    EndIf

    Return locationName
EndFunction

String Function GetTimeOfDay()
    Float gameDays = Utility.GetCurrentGameTime()
    Float dayFraction = gameDays - Math.Floor(gameDays)
    Int hour = Math.Floor(dayFraction * 24.0)
    Int minute = Math.Floor(dayFraction * 1440.0) % 60

    String hourText = hour as String
    If hour < 10
        hourText = "0" + hourText
    EndIf

    String minuteText = minute as String
    If minute < 10
        minuteText = "0" + minuteText
    EndIf

    Return hourText + ":" + minuteText
EndFunction

Function LogTrace(String text)
    Debug.Trace("[narrAItor][papyrus] session_id=" + SessionId + " save_id=" + SaveId + " " + text)
EndFunction

String Function BoolText(Bool value)
    If value
        Return "true"
    EndIf
    Return "false"
EndFunction

String Function IntText(Int value)
    Return value as String
EndFunction
