# Incident: when to call incident_responder yourself

You decide; no need to ask the user first (it is read-only). Call it when a live system (server, service, job, deploy, backup) is broken or degraded AND one of:
- after your own first pass the root cause is still unclear (2 hypotheses rejected, or none fits all the evidence);
- impact is high (production down, data at risk, many users or branches affected) and you are about to propose a restart, rollback or data fix: get the independent read first;
- the user asks for a second opinion.
Do not call it for a known cause with a known fix, or for a bug in code (that is `debugger`). To run the whole incident or an infra change (mitigation, runbook, review, approval, verify, post-mortem), use the **team-ops** skill (workflow `ops`).

How: collect evidence read-only first (the stack's `## incident_responder` notes list the usual commands), put logs, config and a timeline of facts in the context, never your hypothesis. `kit.py run --role incident_responder --effort high --workdir <repo or evidence folder> --task-dir <T> --context <file> --lead <you>`. Compare its root cause with yours; where they differ, collect the evidence it asks for under "Cần lấy thêm" (evidence needed; the role prompts currently use this Vietnamese heading) before acting. Recovery steps still follow the user's authorization rules: it proposes, the user approves.
