# Club Settings

Open ADMIN → System → Club Settings or type SETTINGS. Use Edit settings to open the prefilled form. Review the changes in chat and choose Save settings or Cancel. The draft expires after ten minutes. ADMIN exits. Closing the form alone never saves changes.

For chat entry send SETTINGS EDIT, then one change per message. Use SET WEEKDAY Thursday, SET OPENING 17:30, SET CLOSING 21:00, SET DEADLINE 12:30, SET REMINDER 10:30 or SET REMINDER OFF. Each edit replaces the prior preview and keeps the proposed edits. Only the newest confirmation works. Use SET SHOP or SET LEAGUE followed by the full HTTPS URL. Use the existing host for each destination and public paths without tracking parameters.

Schedule changes apply from the following Monday in Johannesburg. Check the displayed effective date. Late entries use the original TT date and its deadline. The reminder window starts at the chosen time on the day after the TT. The job runner checks every five minutes. Allow at least five minutes before the deadline. Only opted-in members with verified pending results qualify. Switching reminders off leaves member preferences intact. Links update on save.

SETTINGS HISTORY shows the five latest revisions. SETTINGS RESTORE previews the values before the most recent change. Confirming creates another revision with the same timing rules. This preserves the audit trail and the schedule used for prior results.

## Operations

Run python -m app.migrations upgrade before deploying. The additive migration creates club_settings_history. Before the first revision the bot uses event_config and existing defaults. Set WHATSAPP_CLUB_SETTINGS_FLOW_ID to the published club_settings.json Flow ID. Unset this variable to use chat editing alone. The web service uses the existing WHATSAPP_REMINDER_TEMPLATE_NAME and WHATSAPP_TEMPLATE_LANGUAGE variables. Ensure Meta has approved the matching schedule-neutral template.

## Dated events and member messages

From SETTINGS select a tool, use the prefilled form or send UPDATE followed by the requested details. Every change requires a separate confirmation. CANCEL abandons the draft. Selecting a different editor replaces the draft. Each preview expires within ten minutes or at midnight in Johannesburg, whichever comes first.

| Tool | Example chat entry after opening the editor | Effect |
| --- | --- | --- |
| SETTINGS CANCEL | UPDATE 2027-01-05 Club closed | Cancels the scheduled TT. The public reason appears in the menu and NEWS during the preceding and affected weeks. Check-in and reminders stop. Cancelled weeks pause streaks and confer no attendance. |
| SETTINGS HOLIDAY | UPDATE 2027-01-07 07:00 10:00 | Uses the chosen date and hours for that Monday–Sunday week, retaining the regular late deadline and reminder at time of editing. |
| SETTINGS TARGETS | UPDATE 1, 5, 10, 20, 50 | Replaces the list of attendance milestones from next Monday. Existing attendance and results stay intact. |
| SETTINGS WELCOME | UPDATE Welcome to the club! | Adds a short greeting during registration and on profile completion. Consent, privacy and visibility instructions remain. |
| SETTINGS NOTICE | UPDATE 2027-01-10 Club picnic this Saturday | Displays one announcement in the member menu and NEWS until the end of the chosen day in Johannesburg. This does not send a broadcast. |
| SETTINGS UPDATES | | Lists upcoming exceptions and the latest five updates. |

Use RESET in the reason or hours field to restore the regular week. For chat, send UPDATE followed by a date in the relevant week and RESET. Past events and events with entries cannot be changed. To clear a greeting or announcement enter CLEAR in the message field. For announcements choose today as the last day when clearing. Re-enter a previous message or threshold list from history to restore it.

The club_updates table keeps the previous and new values, administrator ID, change time and start date. Run the additive migration before rollout. WHATSAPP_CLUB_UPDATES_FLOW_ID selects the published club_updates.json Flow. With no ID, admins can still use chat. Private achievement notifications retain the opt-in and Meta template requirements.

Set WHATSAPP_CLUB_UPDATES_BLANK_FLOW_ID to the published club_updates_blank.json Flow for empty fields. This variant omits initial values so iOS waits for input. Keep the original Flow configured for existing values. Unsetting the blank variant restores the original editor.
