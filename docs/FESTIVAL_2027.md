# Irene Festival Run volunteers · 22 March 2027

Apply the normal bot migrations before routing traffic to the new release.
The Club Hub entry and VOLUNTEER command work in chat without a Meta Flow.
To enable checkboxes, upload app/flows/assets/festival_2027.json to WhatsApp Manager,
validate and publish it, then set FESTIVAL_2027_FLOW_ID and restart the bot.
Keep option IDs aligned with SLOTS and ROLES in app/flows/festival_volunteers.py.

Try VOLUNTEER 1,2 3,4 or submit the checkboxes. Review and confirm in chat within
30 minutes. MY VOLUNTEER shows the saved choices. Repeat to replace them or
send VOLUNTEER WITHDRAW and confirm removal. Registration closes after
22 March in South Africa. Choices are preferences only.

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

Members can send MY DUTY or MY VOLUNTEER. Changes do not trigger outbound
notifications. Removing availability cancels duties for those slots. Withdrawal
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

Send this example after replacing the coordinator placeholder with a committee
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
- Separate the name (24 characters), meeting point (70), committee number and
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
instructions. In live registration members can send MY DUTY. No messages are
sent automatically. Test with Test Alex before opening registration.
