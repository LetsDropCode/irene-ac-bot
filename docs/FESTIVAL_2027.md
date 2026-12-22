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
       v.confirmed->'roles' AS preferences, v.confirmed_at
FROM festival_volunteers_2027 v JOIN members m ON m.id = v.member_id
WHERE v.confirmed IS NOT NULL AND m.popia_acknowledged
ORDER BY m.last_name, m.first_name;
```

Expiry prevents confirmation but does not purge drafts. Include this table in
post-event data cleanup. Member deletion cascades to the volunteer record.
