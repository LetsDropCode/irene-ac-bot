# Irene AC WhatsApp review • 22 December 2026

## Links

| Destination | Member experience | Reason |
| --- | --- | --- |
| Shop and League | Open Irene Shop and View standings | Existing single-destination buttons |
| Festive calendar, View route and Directions | View route and Open map with the date and provider label | Only use approved run details. WhatsApp or the OS may hand a link off to a navigation app. |
| Meeting coordinates | Native WhatsApp pin when available, Google Maps URL in text mode | Keeps location and navigation features |
| FESTIVE TEXT and disabled interactive messaging | Plain links | Preserves numbered navigation and copyable URLs |
| Weekly captain announcements, including wa.me | Forwardable text | Recipients need all the links in the same message |
| Host editor, approval previews and admin comparisons | Full URLs | Reviewers must be able to inspect the complete destination and compare changes |
| Logo, Graph requests and Flow endpoints | No button | These are service resources, not member destinations |

The bot does not transform arbitrary text supplied by members or hosts into branded links. A missing route must not direct a member to a meeting point instead.

## Admin review

Graph calls use app/graph_api.py (v27.0), including administration and provisioning. The Flow message version (3) and Flow JSON version (7.3) are independent of the Graph version. Meta returned DRAFT and zero validation errors for irene_admin_tt_calendar_v1. The production calendar ID is unset. Keep typed entry and cancellation available even after a future calendar rollout.

| Priority | Observed behaviour | Recommended change and acceptance check |
| --- | --- | --- |
| 1 | Opening ADMIN on Tuesday can generate a code. The dashboard and tool list are separate replies. | Use one read-only overview with the current code if present. Require an explicit TT code action to create one. Verify opening and closing the dashboard leaves event_codes unchanged. |
| 1 | Retry failed says all, but the service selects up to ten. Recovery and retry commands can act immediately. | Show the eligible count, scope and a confirmed action with Cancel. Recheck permissions, eligibility and duplicate sends at execution. Test stale and repeated confirmations. |
| 2 | The ten-row tools menu includes three queue operations alongside member support. | Group queue status, failures and retry under System. Put Latest TT, Pending and Find member first. Provide a return path from each screen. Keep typed aliases. |
| 2 | Missed TT entry uses typed dates. The draft calendar already has a token check, date validation and save confirmation. | Test the draft on an isolated account before publication. Verify cancellation, stale tokens, duplicate saves, and correct date attribution. Then enable by configuration. |
| 3 | Pending and changes use pages of seven. Status and pending also have older branches after the workflow handler. | Keep pagination and stable IDs. Consolidate duplicate handlers after regression tests. Keep event dates and member identity visible before corrections and undo. |

No live admin writes, bulk retries, recovery sends, calendar publication or permission changes are part of this review.

References: [Meta interactive messages](https://developers.facebook.com/docs/whatsapp/guides/interactive-messages) and [Flow version history](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/changelogs).

## Implemented 22 December 2026

ADMIN opens the read-only dashboard. Latest TT offers an explicit TT code action on event day. PENDING lists outstanding entries. Open member leads to History and Correct result. BACK returns from a selected correction to history. ADMIN exits admin drafts.

System groups queue health, failed jobs, retry and recovery. JOBS RETRY previews the oldest ten failures at most. RECOVER TONIGHT uses the latest TT and the same consent, window, pending and duplicate checks as individual reminders. Confirmations last five minutes and are single-use. If eligibility changes, review a fresh preview. JOBS RUN remains the existing explicit worker command.

Meta validated and published irene_admin_tt_calendar_v1 (1654628596196144). Configure WHATSAPP_ADMIN_DATE_FLOW_ID on the web service. To revert to manual dates, unset it and redeploy. ADD TT accepts DD/MM/YYYY or YYYY-MM-DD with or without the calendar. Choosing a date does not save a result. Check the member, event date and result before confirming. CANCEL abandons the draft.
