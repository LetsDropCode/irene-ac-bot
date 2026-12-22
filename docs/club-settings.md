# Club Settings

Open ADMIN → System → Club Settings or type SETTINGS. Use Edit settings to open the prefilled form. Review the changes in chat and choose Save settings or Cancel. The draft expires after ten minutes. ADMIN exits. Closing the form alone never saves changes.

For chat entry send SETTINGS EDIT, then one change per message. Use SET WEEKDAY Thursday, SET OPENING 17:30, SET CLOSING 21:00, SET DEADLINE 12:30, SET REMINDER 10:30 or SET REMINDER OFF. Each edit replaces the prior preview and keeps the proposed edits. Only the newest confirmation works. Use SET SHOP or SET LEAGUE followed by the full HTTPS URL. Use the existing host for each destination and public paths without tracking parameters.

Schedule changes apply from the following Monday in Johannesburg. Check the displayed effective date. Late entries use the original TT date and its deadline. The reminder window starts at the chosen time on the day after the TT. The job runner checks every five minutes. Allow at least five minutes before the deadline. Only opted-in members with verified pending results qualify. Switching reminders off leaves member preferences intact. Links update on save.

SETTINGS HISTORY shows the five latest revisions. SETTINGS RESTORE previews the values before the most recent change. Confirming creates another revision with the same timing rules. This preserves the audit trail and the schedule used for prior results.

## Operations

Run python -m app.migrations upgrade before deploying. The additive migration creates club_settings_history. Before the first revision the bot uses event_config and existing defaults. Set WHATSAPP_CLUB_SETTINGS_FLOW_ID to the published club_settings.json Flow ID. Unset this variable to use chat editing alone. The web service uses the existing WHATSAPP_REMINDER_TEMPLATE_NAME and WHATSAPP_TEMPLATE_LANGUAGE variables. Ensure Meta has approved the matching schedule-neutral template.
