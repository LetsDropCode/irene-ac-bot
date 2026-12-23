# Irene Festival Run volunteers · 22 March 2027

## Festival Admin user manual

Select **Admin manual (PDF)** in the signed-in Hub. Send **VOLUNTEER MANUAL** or **VOLUNTEER TEST MANUAL** in WhatsApp, or choose **Recruitment dashboard → Admin manual** in the corresponding admin roster. The committee receives the same private PDF in each mode.

The race committee can use page 3 for official and practice WhatsApp commands, pages 4–9 for the six phases, and pages 10–11 for a complete rehearsal. Send **VOLUNTEER TEST WEB** before **8 February 2027 at 08:00 SAST** and check the Practice label. Leave official reminders off. Registration closes on 21 March 2027 at 17:00 SAST.

## Implementation notes

Apply the normal bot migrations before routing traffic to the new release.
The Club Hub entry and VOLUNTEER command work in chat without a Meta Flow.
To enable checkboxes, upload app/flows/assets/festival_2027.json to WhatsApp Manager,
validate and publish it, then set FESTIVAL_2027_FLOW_ID and restart the bot.
Keep option IDs aligned with SLOTS and ROLES in app/flows/festival_volunteers.py.

Try VOLUNTEER 1,2 3,4 or submit the checkboxes. Review and confirm in chat within
30 minutes. MY VOLUNTEER shows the saved choices. Repeat to replace them or
send VOLUNTEER WITHDRAW and confirm removal. Closing time follows the schedule set by the committee. Choices are preferences only.

## Private organiser roster

Only authorised organisers should access this query. Keep contact details private.

```sql
SELECT m.first_name, m.last_name, m.phone, v.confirmed->'slots' AS availability,
       v.confirmed->'roles' AS preferences, v.duties, v.confirmed_at
FROM festival_volunteers_2027 v JOIN members m ON m.id = v.member_id
WHERE v.confirmed IS NOT NULL AND m.popia_acknowledged
ORDER BY m.last_name, m.first_name;
```

Expiry prevents confirmation but does not purge drafts. Include this table in
post-event data cleanup. Member deletion cascades to the volunteer record.

## Manage duties in WhatsApp

Run the festival duties migration before starting this version. Existing
confirmed signups begin unassigned. The Meta signup form stays unchanged.

1. From a race committee number, send VOLUNTEER ADMIN or choose Admin → System → Festival volunteers.
2. Select all, assigned or unassigned volunteers. Assigned means at least one duty.
3. Open a volunteer to check their phone number, availability, preferences and current duties.
4. Choose an available time slot and a role. Check with the volunteer before
   choosing a role outside their preferences. Select Confirm change to save.
5. To reassign, choose another role in that slot. Remove duty clears only that slot.
   If the signup or roster changed during review, reopen it before retrying.

Members can send MY DUTY or MY VOLUNTEER. Opt into assignment updates with VOLUNTEER ALERTS ON. Removing availability cancels duties for those slots. Withdrawal
removes all assignments. Changing role preferences alone preserves assignments.

## Committee and registration dates

Set FESTIVAL_2027_COMMITTEE on Railway web to comma-separated WhatsApp numbers
with country codes. Only listed numbers can open the roster and control registration.
An empty list denies everyone. Committee membership does not grant TT admin rights.
Committee members can enter through Club Hub or VOLUNTEER ADMIN.

Registration starts closed. Send VOLUNTEER WINDOW YYYY-MM-DD HH:MM YYYY-MM-DD HH:MM
and confirm the preview. Times use SAST, inclusive at opening and exclusive at closing.
The latest closing time is 2027-03-23 00:00. VOLUNTEER CLOSE followed by confirmation
immediately clears the schedule. Closed registration blocks new entries, edits and
pending signup confirmations. Duty lookup and withdrawal remain available.

Before the scheduled opening, committee numbers can send VOLUNTEER TEST or
select Test volunteer form from VOLUNTEER ADMIN. Use VOLUNTEER TEST 1,2 3,4
for the text alternative. All preview steps check committee access and the
schedule. Confirmation adds an anonymous entry to the shared practice roster.
Use VOLUNTEER once registration opens to sign up for real.

Send VOLUNTEER ADMIN TEST or select Test admin roster from VOLUNTEER ADMIN.
The committee can filter the practice list, select a volunteer, choose an available
slot and confirm a duty change. Test Alex, Test Sam and Test Jo are fictional.
Test entries are identified by number. Practice edits use festival_practice_2027
only and never appear in MY DUTY. Test access ends when registration opens.
The practice table is retained for event cleanup. It contains no member contacts.

## Set up duties for 22 March 2027

Choose **Duty setup** from VOLUNTEER ADMIN TEST to practise. Use VOLUNTEER
ADMIN for live configuration. The two plans are separate. Nothing copies over.
Choose **Create or edit** to get an example using your committee number.

Send this example after replacing the coordinator placeholder with an active coordinator
WhatsApp number. A South African local number or international format works.

```text
VOLUNTEER TEST SHIFT NEW 2 3 05:00 05:30 09:00 4 | East marshals | Gate B | COORDINATOR | Direct runners
```

Use VOLUNTEER SHIFT instead of VOLUNTEER TEST SHIFT for the official plan.
Review the TEST or OFFICIAL label, then select **Confirm shift** within 15 minutes.
Only your latest preview in that environment can be confirmed.

- Period 1 is before the race, 2 during, 3 after.
- Preference categories are 1 Registration, 2 Parking, 3 Route marshal,
  4 Water point, 5 Start and finish, 6 Setup and cleanup, 7 Standby.
- Times are reporting, start and end in SAST on race day. Then enter the required
  headcount (1–999). This example requires four people.
- Separate the name (24 characters), meeting point (70), coordinator number and
  responsibilities (90) with vertical bars. Assigned volunteers see that number.
- Create one entry per shift. Use distinct names or start times. Open an entry
  for its copyable edit command or to disable or re-enable it. Move volunteers
  before changing shift times or disabling a staffed shift.

The signup form collects broad preferences. Once a period has configured shifts,
only enabled shifts in it can be newly assigned. Existing generic assignments
stay visible and must be reassigned to count towards a shift. Unconfigured
periods keep the original role choices without headcount limits.

Open a volunteer and choose their available period. Review staffing, select the
shift and confirm. A full shift or a time conflict from reporting through end
blocks assignment. One duty per period applies. **View duty card** shows the
instructions. In live registration members can send MY DUTY. Opted-in volunteers receive assignment updates. Test with Test Alex before opening registration.

## Recruitment dashboard and search

The GM and other committee members can open the [committee dashboard](https://web-production-5cec.up.railway.app/festival).
Send VOLUNTEER WEB to the bot and enter the five-digit code within five minutes. Keep any leading zeros. Five incorrect guesses while codes are active pause committee sign-in until the five-minute failure count drops below five.
Requesting a new code invalidates the previous unused code. Sessions last four
hours. Sign out after use. Do not forward the code or share contact details.

| WhatsApp command | Practice equivalent | Result |
| --- | --- | --- |
| VOLUNTEER WEB | VOLUNTEER TEST WEB | Link and one-time sign-in code |
| VOLUNTEER STATUS | VOLUNTEER TEST STATUS | Recruitment and shift coverage |
| VOLUNTEER VACANCIES | VOLUNTEER TEST VACANCIES | Understaffed shifts, largest gaps first |
| VOLUNTEER FIND #1 | VOLUNTEER TEST FIND Alex | Search by name, phone or #ID |

Use the dashboard switch to change views before registration opens. Check the
practice label before comparing counts. Practice entries are anonymous and can
be found by test name or number. WhatsApp shows the first nine search matches.
Narrow the search or use the web roster to see all matches.

Confirmed people are counted once. A person with at least one duty is assigned.
Positions count each assignment against its enabled shift. General duties
are listed separately. Vacancies are the sum of missing people per enabled shift.
No configured shifts means there are no targets to measure yet.

Change assignments and configuration in WhatsApp or on the web. Both read the same Railway PostgreSQL
records every 15 seconds while visible, on returning to the tab and on Refresh.
The last update is shown in SAST. If a refresh fails, check the warning and
retry before using the totals. WhatsApp messages are snapshots. Request a
new status after changes.

To rehearse, add a test shift requiring two people. Open VOLUNTEER TEST WEB,
assign Test Alex in VOLUNTEER ADMIN TEST and refresh. Check one place remains.
Remove that duty and check both places reopen. The official roster stays separate.

## Web management, history and exports

Sign in again with VOLUNTEER WEB or VOLUNTEER TEST WEB. The four committee
numbers can now edit. Check **Official** or **Practice** before confirming.
The bot and website share one PostgreSQL roster per mode. After a web save,
request a new WhatsApp status or MY DUTY to see the latest details. Notification status appears in Alerts. An older screen can be rejected after another edit.
Close the panel, refresh and review the latest values before trying again.

- **Overview** tracks enabled positions, race and registration countdowns,
  signups and withdrawals by preference and attention items. The denominator
  excludes general duties. Red indicates below half, amber a remaining gap
  and green a staffed shift.
- **Volunteers** supports name, ID, phone, availability, preference, shift and
  assignment filters. Select a name to show contact details and change duties.
  Contact numbers are masked visually. Authorised browsers receive the full data.
- **Duties** creates named roles and shifts under the seven signup categories.
  Select a duty for staffing, candidate matches, details, edits and enable/disable.
  Preferred candidates appear before alternatives. Check agreement before assigning
  outside preferences. The bot rechecks capacity, availability and conflicts.
- **Vacancies** lists open places. **Settings** changes registration dates or personal
  signup details. Live signups are self-service only. Practice supports adding,
  editing and withdrawing anonymous test entries. The simulated registration
  window rehearses scheduling without restricting test entries. Access to the
  practice environment itself follows the official opening date.
- **Reports** downloads private Excel or PDF registers, allocations, individual
  shift lists, vacancies, unassigned people, race-day sign-in sheets and history.
  Contact details are included where needed. Avoid sharing the whole roster.
- **History** shows a starting balance and subsequent changes in SAST. Earlier
  changes cannot be recovered. Access and exports are logged with the last four
  digits of the committee number. Include the history, simulated window and
  dashboard access records in post-event cleanup.

For a rehearsal, open the practice dashboard. Add a shift, add a test volunteer,
assign them, then send VOLUNTEER TEST STATUS. Change the assignment in WhatsApp
and refresh the dashboard. Check History and export a practice roster. Verify
the official counts remain unchanged. Practice records are never copied to live.

**Home** is the starting point for committee work. It shows priority vacancies,
your coordinator shifts, items requiring attention and recent changes. Use the
shortcuts to allocate volunteers, set registration dates, create shifts and
download reports. **WhatsApp guide** shows commands for the selected environment.

## Responses, alerts and coordinator settings

In **Settings → Add coordinator**, give the person's name, WhatsApp number and
responsibility, for example Water point 2. Use a local SA number or include the
country code. Only add people who agree to have their number shown to assigned
volunteers. Adding a contact does not grant dashboard or general admin access.
Choose that contact when creating or editing a shift in **Duties**. To change
a number, add the new contact, reassign active shifts and deactivate the old
entry. This also cancels the old contact's alert subscription.

- Volunteers choose **Enable duty alerts** after signing up or send
  **VOLUNTEER ALERTS ON**. Use **VOLUNTEER ALERTS OFF** to unsubscribe.
- Coordinators send **FESTIVAL ALERTS ON** from their own number to receive
  roster changes for their shifts. Committee members can use the same command
  or **Settings → Opt into roster alerts** for event-wide coverage. Use
  **FESTIVAL ALERTS OFF** to stop. Adding someone never signs them up.
- Send **MY DUTY** to see each pending assignment and accept or decline using
  the buttons or the numbered commands shown in the message. Each pending
  assignment reserves one position. Declining frees only that position.
  Withdrawal cancels every duty. The committee cannot answer for a live
  volunteer. A committee member can respond to their own duties on the web.
- Changing an assigned role, meeting point, duty instructions, coordinator or
  name requests a new response. Changing only headcount preserves acceptance.
- **Alerts** shows responses, delivery attempts, withdrawals, declines and
  availability removals. Acknowledge reviewed alerts. The roster stays current
  even if notifications are paused or no one has opted in. Meta accepted
  records provider acceptance, not proof of handset delivery. Check uncertain
  sends before taking any manual action. Use Retry for eligible blocked alerts.
- **Settings** controls duty and roster notifications independently. The
  scheduled job runner processes queued updates. Only opted-in recipients
  are eligible and both templates require Meta approval. No automatic resend
  occurs when settings are re-enabled.

### Rehearsal

Use **VOLUNTEER TEST WEB**. Add a fictional coordinator, configure a water
point shift, assign an available practice volunteer, then select their name
in Alerts. Accept one test duty and decline another. Check the vacancy count.
Withdraw a test signup from its profile and review the resulting roster alert.
The WhatsApp practice duty card also supports simulated responses. Practice
contacts, subscriptions and pauses are independent. No practice alert goes
to the live job queue or Meta. Include contacts, offers and alerts in post-event
data cleanup.

### Phase 4 · Messages

Open **Messages → Compose update** for duty-related WhatsApp messages. Choose all confirmed volunteers, unassigned volunteers, pending or accepted assignments, a role, a shift or an individual. Check the names and template preview before confirming. A volunteer with multiple matching assignments appears once. The Hub rejects changed recipient lists. The worker checks eligibility again before sending. Volunteers can reply VOLUNTEER ALERTS OFF.

**Edit reminders** starts with all rules off. Enable a follow-up after 24 hours pending, or reminders for accepted duties 24 hours and two hours before reporting on 22 March 2027 SAST. Only enabled shifts with reporting times qualify. The job runner checks for due reminders on each tick. Enabling a rule can immediately queue overdue reminders within its window. Each rule runs once per assignment. Pausing volunteer notifications in Settings also pauses these sends.

In practice, assign a test volunteer to a shift reporting at 06:00. Enable the rules and use **Simulate reminders** on 21 March at noon for a pending assignment older than 24 hours. Accept it, simulate again at noon, then at 04:00 on 22 March. Check **Alerts** for simulated results. Repeating a time skips previously simulated reminders. No practice action queues WhatsApp messages or changes official settings. In official mode, Meta accepted means WhatsApp took the request, without confirming delivery.

### Phase 5 · Race day

Use **Race day** in the Committee Hub or **VOLUNTEER ADMIN → Assigned → volunteer → Attendance** in WhatsApp. Committee members can record attendance for each current pending or accepted duty on 22 March 2027 SAST. Check-ins can start at midnight. For timed shifts, mark a no-show only from the reporting time. General duties have no reporting time. No-shows require a committee decision.

1. Search by name or #ID, filter by shift and confirm the period. Choose **Check in**. The Hub counts people once and duties separately. The totals follow the shift filter. Name and attendance filters narrow the duty list.
2. Choose **No-show** to flag a gap while reserving the position. Check in a late arrival directly. Use **Reset to expected** to undo a mistake. History keeps the time, channel and editor suffix. Attendance does not change duty acceptance. Automatic reminders skip marked assignments.
3. To replace an absent volunteer, confirm **Release duty** in the Hub or remove the duty from the volunteer’s period in WhatsApp. The signup and other duties remain. Normal removal notifications apply. Open **Find replacement** for the shift and assign someone available. Released attendance remains under past assignments and in reports.
4. Download the attendance and signature register from **Reports** in Excel or PDF. Archived rows use volunteer IDs. Open **History → Attendance** to review corrections.

Before registration opens, use **VOLUNTEER TEST WEB** or **VOLUNTEER ADMIN TEST**. Assign a practice volunteer, mark a no-show, check them in late, reset, mark absent again and release the duty. Assign a second volunteer to the vacancy and check the register and history. Practice uses actual SAST timestamps and bypasses race-day timing. It sends no WhatsApp notifications.

### Phase 6 · Post-race

Open **Post-race** for the live report, shift breakdown, recognition list and thank-you controls. The Excel and PDF reports are also in **Reports**. Each person counts once, including volunteers who checked in for several periods. Recorded duties include archived assignments, so a released no-show and a replacement check-in both count. Unmarked active duties are shown separately. These figures describe attendance, not hours worked. The staffing targets reflect current shift settings.

**Recognition** includes everyone with a recorded check-in, regardless of messaging consent. Volunteers with check-ins in different periods receive the multi-period distinction. Download individual PDF certificates or the complete named set. Archived contributors without a current roster name appear by ID only and cannot receive a certificate or message.

Official certificates and manual thank-yous open on 23 March 2027 at midnight SAST. Volunteers send **VOLUNTEER THANKS ON** to the bot to opt in to one WhatsApp thank-you. **VOLUNTEER THANKS OFF** revokes this consent. **VOLUNTEER ALERTS OFF** stops both duty updates and thank-yous. Enabling duty alerts alone does not opt someone into recognition messages.

Review an individual or **Review all eligible**. The bulk action covers the entire eligible roster regardless of search filters. Check names and the fixed template before confirming. The server verifies Meta approval and wording, checks attendance and consent, and queues at most one thank-you per volunteer. Certificates are downloaded separately. Review provider outcomes in **Alerts**. A queued or unsuccessful attempt cannot be repeated from the Hub. No automatic sends are scheduled.

**Practice rehearsal** — Enter through VOLUNTEER TEST WEB, assign two volunteers, check one in and mark the other absent. Confirm the report includes both outcomes and only the attendee appears in recognition. Download a sample certificate, test opt-out and opt-in, then simulate a thank-you. Verify the simulated status and duplicate prevention. Practice uses its own records and never contacts Meta.
