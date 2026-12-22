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
