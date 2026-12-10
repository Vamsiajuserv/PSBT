# Entry form rules (agreed with the client, 2026-12-09)

Every form where staff record or edit something (drawer, popup or page), for every role.

## Buttons
1. **One main button** — right side, maroon, named for what it does ("Save", "Collect", "Issue 3 items",
   "Send for verification").
2. **Money forms show the receipt after saving** — no separate Print button on the form; print from the
   receipt. Exception: Other Sales prints its bill only after Committee verification (client rule).
3. **No Cancel when the form already closes another way** (drawer / popup with an X or a click outside).
   Cancel stays only in small confirm boxes that have no X (e.g. "Void this receipt?").
4. **Reset only on long forms** (about 5+ fields to fill), on the left of the main button.
5. **Order:** Reset · (second action, only if it does something different, e.g. "Unsold", "Tag later",
   "Save" vs "Send for verification") · main button.
6. **While saving** every footer button is greyed out and the main button reads "Saving…" — one click
   saves once.
7. **A greyed-out main button says why** in one short line (e.g. "Pick a devotee to save.").

## Validation (must)
- The screen checks every field before sending: required fields, numbers (> 0 where it must be, whole
  numbers where it must be), dates (no future where money is involved, end ≥ start), mobile (10 digits
  starting 6–9 for +91), email, UTR (6–40 letters/digits) for Online payments, max lengths.
- The message shows next to the field (or one line above the buttons) in plain words; the form is not sent.
- The server refuses the same bad input on its own (422), with the same plain message — the screen check
  is only for convenience. Each server check has a test (see CLAUDE.md "Tests").
