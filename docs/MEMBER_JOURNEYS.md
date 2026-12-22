# Irene AC member journeys and message housekeeping

This review covers the member-facing routes and the scheduled cleanup. Message counts below refer to replies queued by the relevant handler, excluding separate seasonal welcomes, optional events and scheduled notifications. They do not measure live delivery.

## How members get through each task

| Goal | How to start and what happens | How to recover or leave |
|---|---|---|
| Join | HI → OK → Complete setup. Name, participation and public visibility are required. | NO THANKS declines before creation. If the form is missing, send REGISTER CHAT, then type a full name, then Runner, Walker or Both, then PUBLIC or PRIVATE. HI resumes saved setup. |
| Find options | HI opens a personalised menu or resumes a verified, open TT. MENU or HELP requests navigation directly. | A new MENU always works. Only consecutive identical list replies in the same inbound request are suppressed. A season welcome may appear once at menu entry. |
| See announcements | Send NEWS from the menu or chat. | Check-in no longer sends the shop and league announcement automatically. |
| View details | MY PROFILE shows activity type, sharing and lifetime activities. My progress shows PBs and recent runs. | Edit profile, My progress and Menu are on the card. A long profile may need a separate control message. |
| Edit details | Tap Edit profile or send EDIT PROFILE. Use the prefilled form or send EDIT CHAT for chat buttons. | CANCEL stops a chat edit. An expired form requires a fresh request. Opening the profile overview no longer supersedes an open form. |
| Check in | Send the TT code or use Submit result to request the code prompt. Successful check-in includes the monthly goal when available and the next action in one reply. | Bad codes do not create a verified attempt. The existing event window and next-day deadline still apply. |
| Run | Choose 4, 6 or 8 km → enter time → review → Confirm. | Edit reopens entry. The immediate receipt remains because pace, position and coaching are calculated separately. |
| Walk or work out | Type a description such as “45 min walk” → review → Confirm. | Edit replaces the draft. Viewing the saved workout omits the distance when none exists. |
| Participate in both | Choose a timed distance or workout at each TT. | RESUME follows the saved activity mode. A profile preference is only a default for an unclassified entry. |
| Correct a result | FIX RESULT opens a separate proposed change while corrections are allowed. | The completed result stays intact until confirmation. A duplicate confirmation cannot create another result. |
| Track progress | MY PROGRESS, MY PBS, MY STREAK, MY GOAL and MY RECAP answer different questions. | MY SEASON shows this year. MY HISTORY lists prior years. MY HISTORY 2026 PAGE 2 is an example of paging. |
| Compare results | Leaderboards → tonight, season, overall or personal ranking. | STOP LEADERBOARD hides results. START SHARING restores public visibility with consent. Neither command erases history. |
| Choose notifications | Open Notifications for individual options or send REMINDERS ON, MILESTONES ON or RECAPS ON when available. | Use OFF for the corresponding preference. Cleanup does not change preferences, attendance or achievement records. |
| Shop and league | Club Hub groups news, available festive runs, shop and league. SHOP and LEAGUE return their respective links. | MENU returns to the bot. |
| Privacy | PRIVACY explains choices. MY DATA retrieves stored details. | DELETE MY DATA withdraws consent. CONFIRM DELETE is the separate irreversible action. CANCEL DELETE leaves consent withdrawn. |
| Seasonal activities and admin | Existing festive feature flags, captain actions, event notices, admin corrections and reports retain their own routes. | Their jobs are excluded from ordinary WhatsApp reply expiry. Existing access checks still apply. |

## Housekeeping and release

Back up the database and apply `python -m app.migrations upgrade` before starting the updated app. The new migration adds one coordination table. The first authenticated /jobs/run call of each Johannesburg calendar day runs cleanup after the normal job batch. The marker and cleanup commit together. A failed pass is retried on a later tick. Verify the scheduler is running and look for the daily aggregate counts in application logs.

| Record | Action |
|---|---|
| Completed whatsapp_send | Clear payload and error after 7 days from last update. Delete ordinary outbound replies and unkeyed rows after 30 days. Keep other deduplication keys, which may contain recipient identifiers. |
| Failed whatsapp_send | Delete ordinary outbound replies and unkeyed rows after 60 days. A deleted failure can no longer be retried. Special keyed failures remain available for manual review. |
| Processed inbound tracking | After 30 days from processing, clear sender and error. Retain the opaque message ID and status to reject replay. In-flight and failed inbound records are excluded. |
| Expired member forms | Clear the token and expiry only. Form submission enforces the 30-minute limit independently. |
| Other data | Preserve pending and running jobs, TT follow-ups, reminders, attendance, milestones, leaderboard standings, consent, saved drafts, corrections and member history. |

This is targeted transport cleanup. It does not expire phone chat history, backups, provider logs or every background job. A code rollback stops future runs but cannot restore expired payloads. Do not restore a backup over newer results to recover a message.

## What to check next

1. On iOS and Android, try both forms, close without saving, then finish in chat. Check large text, long names, private sharing and an expired form. Verify all action labels are readable.
2. On a test event, interrupt each activity at review, open the profile and resume. Confirm once, repeat Confirm and verify one result. Try a correction, then check history, PBs and milestones.
3. Compare two similar TT evenings using aggregate counts of replies per completed check-in, unfinished verified attempts, corrections, repeated help requests and failed sends. Compare runners and walkers separately. Keep message contents out of analytics.
4. Prioritise a clearer recovery prompt if unfinished attempts rise. Check whether members find the detailed history via My progress. Avoid automatic draft expiry until the event window, consent and recovery implications have been reviewed.
