# WhatsApp Cloud API v27.0

All transports and provisioning scripts use app/graph_api.py. The webhook
subscription version in Meta's app dashboard is managed separately.

Production schedules feedback after validating the signature, destination,
message content and duplicate status. The first background task sends a read
receipt with typing before queued replies. It skips messages over 25 seconds
old and never retries. Set WHATSAPP_TYPING_ENABLED=false for receipts alone.
Set WHATSAPP_READ_RECEIPTS_ENABLED=false to disable both. Restart after changes.

## Username rollout

The migration adds whatsapp_member_identities for this single WhatsApp business.
When a signed message includes a phone and a business-scoped ID in
messages[].from_user_id or a matching contacts[].user_id, the bot can link
the ID to an existing member. Deleting a member deletes that link.
Conflicting IDs cannot overwrite a binding. Names and handles grant no access.

Phone-based routing remains in effect. Before enabling phone-free access,
verify real webhook samples, provide explicit account linking and recovery,
review reassigned numbers and ID changes, and test outbound delivery, reminders,
privacy exports, erasure and admin isolation with a username-only test account.
Never use the observation table alone as authorization.
