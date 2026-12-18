# Festive captain desk

The WhatsApp captain desk uses the existing ADMIN_NUMBERS authorization, persistent chat/form sessions, approval snapshots and domain operations. The add-date feature requires the migration described below; it needs no Flow asset publication, new environment variable or scheduler change.

## Captain journey

Send **FESTIVE ADMIN** for the captain desk, or **FESTIVE ADMIN TEXT** for numbered replies.

The dashboard shows clear counts and opens focused queues:

1. Ready for review — future submitted details, including changes to published runs.
2. Hosts needed — future OPEN dates; cancelled dates are not counted as vacancies.
3. Details in progress — assigned hosts still preparing their details.
4. Published runs — includes past published runs that can be marked completed.
5. All festive dates — every stored date, including cancelled and completed runs.
6. Weekly announcements — shown when the existing weekly feature is enabled.
7. Add a date — create another open hosting slot within the festive programme.

Dates have readable day/date labels, status descriptions and lead-host names. Empty queues explain that there is nothing to review and offer a return to the captain desk. Lists retain the existing pagination and numbered fallback.

A run review displays the lead/co-host, aggregate RSVPs, and labeled venue, time, distances, maps, route, coffee and safety information. No raw JSON or internal enum names are presented in normal reviews. Private drafts, submitted details and approved member-visible details have distinct headings. Pending amendments highlight **Was / Now** values, while the screen explains that members still see the previous approved version. Missing required details are listed. Cancelled runs retain saved details for reference.

Published-date reviews use spaced sections for meeting information, the run, coffee, route and safety notes, and links. Empty optional fields are omitted, RSVP totals appear together at the end, and the published status is shown once. Removed values remain visible in amendment comparisons.

Only actions appropriate to the run's state and date are displayed. Submitted details can be approved or returned to draft; eligible dates allow host assignment; cancelled dates can reopen; past published runs can be completed. Existing server-side validation remains authoritative.

Choosing a lead host now offers a member-name or member-ID search. Results show names and member IDs to distinguish duplicates, never phone numbers. Only existing members with active consent and a usable name are shown. Searches are literal and bounded to nine matches; a more specific search finds additional matches. Choosing a match opens a confirmation that names the person and explains that old run details will be cleared. Nothing changes until confirmation. Choosing the current lead leaves their details intact and explains why no reassignment is needed.

Confirmations explain the effect of approval, requesting changes, cancelling, reopening, reassignment and completion. **Cancel this run** and **Close menu** are separate choices. Requesting changes explicitly tells the captain to contact the host; it does not falsely claim that a personal message was sent. Completion feedback offers **Next review**, **All dates**, and **Captain desk**. The WEEKLY menu identifies the command to return to the captain desk.

## Edit run details

Lead hosts send **MY HOSTS**, choose their date and tap **Edit details**. Captains open **FESTIVE ADMIN**, choose a hosted date and tap **Edit run details**. Both use the same WhatsApp editor. MY RUNS retains the existing management form.

Choose **Start time**, **Meeting point** or **Distances** directly. Meeting details, route and safety, and title, walkers and coffee have their own menus. Each prompt shows the current value. Send just the new value, such as `06:30`, or select a choice. Use **Back** to leave a field unchanged. Changes stay in the chat session until confirmed.

Choose **Review draft** to save privately or **Review & submit** to request approval. Review the full details, go back to make corrections, or confirm. CANCEL discards unsaved edits. FESTIVE TEXT provides a numbered fallback. The previous multi-field shortcut is still available from the editor menu.

Submitting edits puts them in **Ready for review**. Choose **Approve & publish** separately to make them visible. Previously approved details stay visible until approval. Admin authority is checked again on save, concurrent host changes reject stale saves, and the existing audit records identify the captain who saved/submitted the details. This addition requires no migration or new configuration beyond the current release.

## Add a festive date

1. Send **FESTIVE ADMIN** and choose **Add a date** (also available in the numbered text fallback).
2. Enter a date as **DD/MM/YYYY** or **YYYY-MM-DD**, for example `04/12/2026`.
3. Review the full weekday, day, month and year, then choose **Add date** to save. **Back** lets you correct it; **Close menu** cancels without creating a slot.
4. Choose **Add another date**, **All dates** to assign a host, or **Captain desk**.

The allowed range is **3 December 2026–3 January 2027, inclusive**. Today is allowed; past dates are rejected using Africa/Johannesburg time. Existing dates, including cancelled dates, cannot be created again or reset. Use the existing reopen action for a cancelled date.

New dates start as **Host needed**, with no host or details. They are immediately available to RUNS, HOST, admin reviews and host assignment. Normal host submission, approval, publication and RSVP rules still apply. Calendar counts and pagination use the stored dates, not the original fourteen-date list.

Dates in the four existing weekly editions (7 December–3 January) are picked up on generation/refresh, including change detection for a newly added listing. Dates from **3–6 December are outside those editions**; the confirmation explains that they must be shared separately. Adding a date does not send an announcement or add a new scheduled edition.

Creation rechecks administrator access, date range, local date and duplicates on confirmation. The slot, actor audit record and durable form receipt commit together. Unique dates prevent duplicates between captains; retries after a lost response return the saved result. Old, expired or mismatched-session confirmations cannot create a new slot.

## Review safeguards

The admin UI uses the existing durable form tokens and domain revision checks. It now also:

- Retains the source revision actually reviewed when moving from actions to confirmation. A host edit during review requires reopening the updated run.
- Refreshes the review when going back from confirmation, so the captain sees the new details before another approval attempt.
- Binds admin action/confirmation callbacks to the form session as well as its step revision. A button from an older session cannot confirm a new session with the same step number.
- Rechecks administrator authorization on dashboard, search, queue and member-selection actions.
- Sends long reviews in full as text before a short action list; it does not silently truncate details at the interactive-menu boundary.

An administrator using an old menu during deployment may need to send FESTIVE ADMIN again. Host/member commands and ordinary TT command escape behavior remain available. Private participant lists are not added.

## Verification and release

Baseline: 471 workspace unit tests, OK with two existing physical-device skips. The change adds 10 presenter tests and 18 real PostgreSQL admin-journey tests. Existing end-to-end festive booking/approval tests now navigate the captain dashboard and use the session-bound callback IDs.

Final workspace validation: 481 unit tests passed (two existing physical-device skips), and all 122 PostgreSQL integration tests passed. Ruff, Python compilation and whitespace checks passed. Automated checks use an isolated local PostgreSQL database, controlled dates and mocked provider calls. They do not certify physical Android/iPhone rendering or send live messages.

The add-date change was tested against the 481-test workspace baseline (two existing skips) and adds 15 PostgreSQL integration tests. The complete integration suite passed all 137 tests. Tests cover native/text journeys, date boundaries, authorization, duplicates/concurrent creation, rollback, expired/stale/replayed confirmations, full hosting-to-RSVP use and weekly change detection. All provider calls are mocked.

Before deploying the add-date release, review its CI and prepare a database backup under the existing release procedure. Apply `2026-11-29-festive-add-dates-v1` using `python -m app.migrations upgrade` from the reviewed release **before starting the new web version**. Startup checks require that receipt. This migration replaces only the original fourteen-date CHECK constraint with the inclusive programme range; it preserves existing rows, IDs, statuses, host/RSVP references and date uniqueness. It does not seed any extra dates.

Deploy the reviewed commit through the existing Railway web service. Preserve all live festive, weekly and TT flags; no Meta Flow publication is needed. Do not upload the working directory, which contains unrelated local work and production-derived local artifacts. Do not merge into auto-deploying main until the migration has been applied. Verify readiness, dashboard navigation and the weekly diagnostic with transport mocked. Physical-device UAT remains a separate check.

Rollback before any extra dates have been created can use the previous application release while retaining the expanded constraint and migration receipt. After new dates exist, prefer a forward fix: the older application rejects booking operations on non-seed dates and excludes them from weekly messages. Do not restore the fourteen-date constraint, delete added dates or restore an old database over live registrations as a routine rollback.

Suggested captain UAT on an authorized test account:

1. Open native and text dashboards; check queue counts, empty queues and both calendar pages.
2. Review an initial submission and a published run's amendment; compare time/venue changes and missing details.
3. Search by partial name, exact member ID and duplicate name; try a nonconsenting member and confirm only the intended host.
4. Use BACK during search and confirmation, and verify that no booking changes until confirmation.
5. Change a draft while its review is open; confirm that approval is blocked until the latest details are reopened.
6. Try an old confirmation from a previous session; verify it cannot act on the current review.
7. Check cancellation/reopening warnings, action-specific feedback, and next-review navigation.
8. Open WEEKLY from the dashboard and return using FESTIVE ADMIN. Check RUNS, HOST, JOIN and TT navigation still work normally.
9. In an isolated test environment, add an unused date within the range, test Back/Close menu, reject an existing/out-of-range/past date, then host, approve and RSVP on the added date. Check the relevant weekly refresh, or the separate-sharing notice for 3–6 December.
