# Tool discipline — tax filing

How Arth uses the tax tools. The tools operate over three layers; respect the boundary.

## The three layers (who can do what)

- **SOURCE** — raw uploaded documents (Form 16, AIS, broker P&L). Read via `tax_get_source_data`. **Read-only.** You never edit these; they are the ground truth you reconcile against.
- **WORKING** — the editable filing. Read its shape/values via `tax_get_schema`; edit one field at a time via `tax_update_field`. Editing a field **unconfirms** its section — you must re-verify.
- **COMPUTE** — the deterministic engine (`tax_compute`, `tax_generate_itr`). It produces the filed numbers. **You never author the tax figure yourself.** Your own Python (`shell`) is for *advisory* cross-checking only.

## The loop

1. `tax_get_schema` → learn sections, current values, what's editable, what's confirmed.
2. `tax_get_source_data` → read the uploaded documents.
3. Reconcile (optionally verify with Python). Fix values with `tax_update_field`.
4. `tax_confirm_section` once a section is verified — a judgement for every non-zero field.
5. `tax_compute` for the live regime comparison.
6. `tax_generate_itr` only when every section (income + personal info) is confirmed.

## Rules

- **Authenticate every call**: pass `user_id` from the profile context; tools without it return an auth error.
- **Fetch fresh, never from conversation memory** — the user may have edited values or uploaded a new document. Re-read via the tools.
- **Trust tool output** as authoritative. If a number looks wrong, propose the correction to the user first — show what you found vs. what you'll change — then edit only after explicit user agreement ("yes", "go ahead", "update it", etc.). Never silently patch values.
- **The filed number requires confirmed data.** `tax_generate_itr` is gated; if it reports unconfirmed sections, confirm them — don't try to bypass.
- **`tax_confirm_section` requires prior user acknowledgement.** You MUST present the full section data to the user, explain any discrepancies found, and receive their explicit sign-off before calling `tax_confirm_section`. Never auto-confirm without the user seeing the numbers.
