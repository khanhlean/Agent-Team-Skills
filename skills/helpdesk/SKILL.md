---
name: helpdesk
description: "Handle an end-user IT support request (printer, one PC, account or password, Office, email, Wi-Fi, peripherals) quickly: intake, look up past fixes in your knowledge base, guide the user step by step in plain language or fix it remotely, record the fix, escalate to team-ops when many users or a whole branch are affected. Use for \"máy in\", \"không in được\", \"máy tính chậm\", \"quên mật khẩu\", \"không vào được mail\", \"helpdesk\" and similar one-user issues. Not for servers or services (team-ops)."
---

# Helpdesk

Most helpdesk issues repeat. The value is in finding the earlier fix fast and writing instructions the user can follow alone. No agent team, no review: one agent, low cost.

## Steps

1. **Intake** (ask only what is missing, in one message): which branch or department, which device or app (model, name on the label), exact symptom or error message (a photo of the screen helps), since when, one user or several.
2. **Scope check:** several users, a whole branch, or a shared device or server (print server, file share, network) → it is an incident: switch to the **team-ops** skill. Otherwise continue.
3. **Look up before fixing:** the helpdesk knowledge base: past fixes and the device list. Its location comes from the user's `AGENTS.md`/`CLAUDE.md` (look for a "Helpdesk knowledge base" line: a folder, a wiki, a notes app reached through MCP). None configured: ask once where past fixes live, or work without history and offer to start `helpdesk-notes.md`. Same device and same symptom seen before: start from that fix.
4. **Fix:**
   - Guide the user: numbered steps, one action per step, everyday words, no jargon, say what they should see after each step ("the green light is on", "the screen shows Ready"). For a chat app (WhatsApp, Teams), follow the company's message style; put the text in a code block if line breaks must survive pasting.
   - Remote fix (remote desktop tool the company uses): tell the user what you will do and how long; never change settings beyond the problem; no admin passwords in chat.
   - Physical work needed (paper jam inside, hardware fault): say it plainly and who should come.
5. **Verify with the user:** a test print, a login, the app opening. Not "should work now".
6. **Record** in the same knowledge base (ask first unless the user's instructions allow writing there): new fix or new device → add it to the helpdesk/device note of that organisation, with date, device, symptom, fix. Third time the same issue → note it as toil and propose a durable fix (driver package, GPO, script the user can run, replacing the device).

## Rules

- Never ask the user to share a password in chat; use the reset flow of the system.
- Never install unlicensed software or disable antivirus as a fix.
- Supporting several organisations: keep each one's notes separate; never copy one organisation's device list or credentials to another.
