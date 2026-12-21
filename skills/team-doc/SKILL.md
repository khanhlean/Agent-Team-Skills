---
name: team-doc
description: Write a document others will act on (proposal, BOD report, solution architecture, SOP, handover, training material) through workflow doc (reader brief, sourced facts, lead drafts in the user's voice, cross-vendor critique from the reader's view, revise, user approves), with the current agent as lead. Use when the user asks for a document meant for a manager, board, client, partner or staff ("soạn đề xuất", "báo cáo BOD", "tài liệu kiến trúc", "SOP", "tài liệu bàn giao", "tài liệu đào tạo"). Short chat messages and emails are drafted directly, without this workflow.
---

# Team doc: workflow `doc`

This skill is the writing process. Roles, vendor choice, CLI calls and logging come from the **team-core** skill (sibling folder `../team-core/`): read its `SKILL.md` first and follow it. Steps, levels and conditions are in `../team-core/workflows/doc.json`; show them with `kit.py plan doc --level <S|M|L> --lead <you> --stack none`.

## Process rules specific to documents

- **You write, workers critique.** The draft is in the user's voice (a writing-style or voice guide if the user keeps one, and the reader's profile note if the user keeps one). A worker never writes the document.
- **Every number has a source** in `facts.md`. A gap is written "TO BE PROVIDED" and asked, never estimated to fill the page.
- **Reader first.** The brief names the reader and what they must decide or do; the first lines of the document say it. Follow the frame the user set for that reader (e.g. board: Hook → Evidence → Business impact → Recommendation).
- **Sending is the user's act.** Emailing, posting, presenting or sharing outside is never done by you or a worker without the user's explicit go (it is an L3 action in their rules).
- Sensitive content (salary, cost price, customer data, internal problems) is checked against the reader before approval.

## Workspace

- Task folder `docs/<project>/<doc>/` in the project's repo, else ``${TEAM_CORE_TASKS:-~/.team-core/tasks}`/doc/<project>/<doc>/`: `brief.md`, `facts.md`, `draft.md`, `critique.md`, final file.
- `--workdir` = the task folder. The final document is saved where the user keeps it (their notes, the repo, or a doc they choose).

## Report

Reader and purpose, level, the final document location, critique points accepted and rejected (with why), open "TO BE PROVIDED" items, and the `kit.py report` table.
