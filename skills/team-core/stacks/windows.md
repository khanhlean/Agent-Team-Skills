# Stack: Windows Server

General knowledge about Windows Server infrastructure (PowerShell, Task Scheduler, Active Directory/GPO, IIS, file shares, backup). Anything specific to one environment (server names, domain, shares, backup schedule) belongs in that repo's AGENTS.md.

## all
- Every change to a running server needs: who is affected (users, branches), expected downtime, backup or restore point before, rollback steps, how to verify after.
- Credentials never in scripts: use Windows Credential Manager, `SecretManagement`, or a gMSA/service account; never `-AsPlainText` with a literal.
- Check PowerShell version (`$PSVersionTable`): Windows PowerShell 5.1 and PowerShell 7 differ in modules and syntax.

## coder
- Scripts: `Set-StrictMode -Version Latest`, `$ErrorActionPreference = 'Stop'`, `try/catch` with logging, `-WhatIf`/`SupportsShouldProcess` for anything that changes state, idempotent (safe to rerun).
- Task Scheduler: run as a least-privilege service account, "run whether user is logged on or not", full paths, log to file, avoid overlapping runs.
- Text files: keep the existing encoding and line endings (UTF-8 with/without BOM, CRLF); 5.1 reads UTF-8 without BOM as ANSI.

## code_reviewer
- Does the script handle partial failure (network share down, locked file) without leaving half-done state?
- Paths with spaces quoted; no hard-coded drive letters or user profiles unless AGENTS.md says so.

## security_reviewer
- ExecutionPolicy bypass, plain-text credentials, `Invoke-Expression` on input, `Everyone`/`Authenticated Users` with write or full control on shares/NTFS, Defender exclusions or disabling, RDP exposed, local admin rights granted to users.
- AD/GPO: changes to privileged groups (Domain Admins, Administrators), password/lockout policy, delegation.
- IIS `web.config`: directory browsing, debug/custom errors off in production, request size limits, TLS.

## incident_responder
- Usual first evidence: Event Viewer (System, Application, and `Get-WinEvent -FilterHashtable @{LogName='System'; StartTime=...}`), `Get-Service`, Task Scheduler history (last run result codes), `Get-PSDrive`/free disk, IIS logs, backup job logs.
- Common causes: disk full, expired password of a service account, Windows Update reboot, certificate expired, share permission change, time sync (Kerberos fails beyond 5 minutes skew).

## change_reviewer
- Export before change: GPO backup (`Backup-GPO`), DNS zone/DHCP scope export, share/NTFS ACL (`Get-Acl`/`icacls /save`), registry key export, scheduled task XML.
- Affected objects enumerated before modifying (users, computers, OUs, scopes), and the script previewed with `-WhatIf`.
- Transcript/log on (`Start-Transcript`) so what ran can be audited.
- Reboot or service restart needed? Planned outside branch working hours; Windows Update pending reboots checked first.

## auditor
- security: open ports (`Get-NetTCPConnection -State Listen`), firewall profiles, RDP exposure and NLA, members of local Administrators and Domain Admins, patch level (`Get-HotFix`, last update date), Defender status and exclusions, SMBv1 off.
- access: enabled accounts not logged on for 90+ days, accounts of people who left, share and NTFS permissions with Everyone/Authenticated Users write, shared accounts.
- backup: Windows Server Backup or the backup tool's job history, destination (same server?), retention, last successful job, last restore test (ask if no evidence).
- health: free disk, service account password expiry, certificate expiry, Task Scheduler last result codes, time sync (`w32tm /query /status`).

## lead
- Collect evidence read-only before any restart or reboot. Servers with users at several branches: plan restarts outside working hours unless the user says otherwise.
- Workers never get RDP, domain admin or production credentials; they work on the scripts in the repo only.
