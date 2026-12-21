# Stack: Linux infra

General knowledge about Linux infrastructure (Docker, systemd, nginx, cron, CI). Anything specific to one environment (hosts, paths, deploy process) belongs in that repo's AGENTS.md.

## all
- Every change to a running system needs: who/what is affected, expected downtime, backup taken before, rollback steps, how to verify after.
- Secrets never in the repo, image layers, unit files or CI logs: use env files with tight permissions or the CI secret store.
- Pin versions (base images, packages, actions); `latest` makes deploys unrepeatable.

## coder
- Docker: run as non-root (`USER`), multi-stage builds, no secrets in `ARG`/`ENV`, `HEALTHCHECK` if the service has one.
- systemd: `Restart=on-failure`, explicit `User=`, `After=`/`Wants=` for dependencies, `systemctl daemon-reload` after unit edits.
- Shell scripts: `set -euo pipefail`, quote variables, idempotent (safe to rerun), log what they change.
- cron: absolute paths, explicit env, output to a log, a lock (`flock`) if runs can overlap.

## code_reviewer
- Does the deploy need a manual step or a restart? Is it in the deploy notes? Can it be rolled back by redeploying the previous version?
- Health checks and restart policy: will a crash loop hide the error or fill the disk with logs (log rotation)?

## security_reviewer
- Exposed ports and bind addresses (`0.0.0.0` vs `127.0.0.1`), `--privileged`, host network, Docker socket mounts, sudoers `NOPASSWD`, world-writable files, `curl | sh`.
- nginx: TLS settings, `server_tokens off`, upload size limits, proxy headers (`X-Forwarded-*`) trusted only from the proxy.
- CI: secrets exposed to forks/PRs, third-party actions not pinned to a commit.

## incident_responder
- Usual first evidence: `systemctl status <unit>`, `journalctl -u <unit> --since ...`, `docker ps -a`, `docker logs --since ...`, `df -h`, `df -i`, `free -m`, `dmesg -T | tail` (OOM killer), nginx error log, recent deploy/CI run.
- Common causes: disk or inode full, OOM kill, expired certificate, port already in use, permission change after deploy, DB connection limit, cron overlap.

## change_reviewer
- Firewall/SSH changes: is there a second session or console access kept open while testing, and a timed auto-revert (`at now + 5 min` restoring the old rules)?
- Docker: is the old image tag kept for rollback, volumes backed up before a compose change, `docker compose config` checked before `up`?
- systemd/nginx: `nginx -t` or `systemd-analyze verify` before reload; reload instead of restart where possible.
- Package upgrades: pinned versions known, reboot needed?, kernel/driver changes have a fallback boot entry.

## auditor
- security: `ss -tulpn`, `ufw status verbose`/`nft list ruleset`, `sshd -T | grep -Ei 'permitrootlogin|passwordauthentication'`, `getent group sudo`, `last -n 20`, pending updates (`apt list --upgradable`), unattended-upgrades on?, Docker containers with `--privileged` or host network.
- backup: what tool and schedule (`systemctl list-timers`, crontab), where copies go (same disk?), retention, last success in logs, and the last real restore test (ask if no evidence).
- health: `df -h`, `df -i`, `free -m`, certificate expiry (`openssl x509 -enddate`), failed units (`systemctl --failed`), log sizes under `/var/log`, time sync (`timedatectl`).

## lead
- Collect evidence read-only before any restart: a restart destroys in-memory state and often the log you need.
- Production changes follow the repo's AGENTS.md and the user's authorization rules; workers never get SSH or production credentials.
