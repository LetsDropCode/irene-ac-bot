# WhatsApp member forms

Keep `MEMBER_FORMS_ENABLED=false` during rollout. Back up the database and run
`python -m app.migrations upgrade` before starting the new application, even
with forms off. The migration adds two nullable fields and a trigger that
invalidates a pending form when profile details or consent change.

## Configure Meta

Use the bot's WhatsApp Business Account ID (WABA ID), with `WHATSAPP_TOKEN`
and `PHONE_NUMBER_ID` configured. These commands create or update drafts on
Meta and report validation errors. They send no member messages.

```sh
python scripts/configure_admin_date_flow.py --flow register --waba-id "$WABA_ID"
python scripts/configure_admin_date_flow.py --flow edit --waba-id "$WABA_ID"
```

Preview both drafts in WhatsApp Manager. Repeat each command with
`--publish` after approval. Use the reported IDs in the bot environment.

```ini
WHATSAPP_REGISTRATION_FLOW_ID=<register ID>
WHATSAPP_PROFILE_FLOW_ID=<edit ID>
MEMBER_FORMS_ENABLED=true
```

Restart the bot. A missing ID leaves that path in chat. The script reuses
published v1 forms by name. For later JSON revisions use new versioned names.

## Device checks

- From a new number send HI. Check that NO THANKS creates no profile.
  Reply OK to consent. Verify only the form arrives when enabled. Send REGISTER CHAT if it does not appear.
  Submit a compound first name, Both and Private. Confirm the profile shows
  the correct details and no result was created.
- Send MY PROFILE, tap Edit profile or send EDIT PROFILE directly. Check the current details are prefilled.
  Change participation and verify visibility stays private.
- Send REGISTER CHAT or EDIT CHAT and finish through chat. Try the old form and verify
  the chat choices remain. Check Edit name and Change type independently.
- Each new form replaces the previous one. After 30 minutes send HI for
  unfinished registration or EDIT PROFILE to request a fresh edit form.
  Registration already partway through chat continues there.

To roll back, disable the flag and restart. Outstanding replies are rejected
while disabled. Leave the migration installed.
