# Integration contracts

Version pins, endpoint shapes, and verification status per integration.
"Unverified" means the client exists but has never been exercised
against a live service.

## CI API (`/api/v1`) — bearer-token automation surface

Transport requirements: the API shares the portal's HTTP(S) endpoint —
production deployments MUST terminate TLS in front of it (the bearer
token is a credential; plaintext HTTP exposes it to any on-path
reader). The token value is shown once at creation; only a SHA-256 is
stored, so recovery means re-minting.

Rate limiting: the application does not impose its own request-rate
limit — automation polling is expected traffic. Deployments that need
throttling MUST apply it at the TLS-terminating reverse proxy (e.g.
nginx `limit_req`). Failure behavior is fail-closed either way: an
overloaded API returns 5xx, never a silently wrong answer. Token
creation itself is the rate control for write traffic — scope `run` is
required for any mutation, and every mutation is audit-recorded with
the token name.

Retry semantics (P3.14, ISS-022): `POST /executions/<id>/retry` queues
a NEW execution chained via `retry_of` — it never mutates or relaunches
the original row in place, even for UNKNOWN executions. The operator
intent is explicit and audited (`api.execution.retried`); automatic
in-band relaunch after a retry-blocked failure remains impossible by
design (Windows no-relaunch policy, ISS-022).

## Buildbot (orchestration) — `testorchestrator/adapters/buildbot.py`

- Role: execution orchestration only; the portal owns immutable
  execution definitions, scheduling, and authorization.
- Master: **4.3.0 bundled**, loopback-only REST
  (`http://127.0.0.1:8010/api/v2/`); PB listener on `:9989` for
  workers. Provisioned at install by `scripts/provision_buildbot.py`
  (idempotent, credential-preserving on rerun).
- Auth: REST uses HTTP Basic (`buildbot_username` +
  `buildbot_credential_ref` SecretRef); workers authenticate over PB
  with per-worker passwords issued/rotatable via the Admin UI.
- Operations: `POST` buildrequest (submit), `GET` build/buildrequest
  (poll/reconcile), `POST` control cancel; assignment commits BEFORE
  the buildrequest exists, so a claimed build can never outrun the
  DISPATCHED row. Ambiguous timeout → reconcile, never blind
  re-submit. Dispatch state is durable (`outbox_events`), survives
  restart.
- Workers: `to-local` (controller-local), `to-ssh-dispatcher`
  (agentless SSH), remote `buildbot-worker` 4.3.0 hosts — all three
  paths exercised end-to-end on a clean install.
- Status: **verified live** on the 2.5.0 candidate
  (`docs/acceptance-2.5.0.md`).

## Agentless SSH — `scripts/to_ssh_exec.py`

- The `to-ssh-dispatcher` worker launches a detached remote process
  group (`setsid` session leader writes its PGID to `run.pid`),
  monitors over the exec channel, and collects results over SFTP.
  Channel fds are fully redirected so the exec channel closes
  immediately — no remote shell holds it open for the run lifetime.
- Host keys are pinned through the Admin UI (first-contact capture,
  explicit approve, verified fingerprint before any auth).
- Cancel: portal-side `_ssh_remote_cancel` verifies the approved
  fingerprint, reads `run.pid`, and terminates the remote process
  group (`TERM` then `KILL`, confirmed via `kill -0`) — a CANCELED
  state is only recorded after confirmed termination, otherwise the
  kill is logged as `UNCONFIRMED`.

## KRE (execution) — `testorchestrator/adapters/kre.py`

- Boundary: connect-only. Never installs/imports/upgrades/licenses KRE.
  Executable presence ≠ licence readiness.
- Invocation: subprocess argv array (no shell), `start_new_session=True`
  (process-group kill for tree cancellation), per-attempt isolated
  workspace at recorded source SHA + dedicated report dir.
- Args (Katalon-documented shape, version-aware, may need per-version
  overrides): `-noSplash -runMode=console -projectPath= -testSuitePath=
  -executionProfile= -browserType= -reportFolder=`.
- Probe: `<exe> -version` (30s). Captures stdout/stderr to `logs/`,
  timestamps, exit status, PID. Error classes: license/config/
  infrastructure/execution — missing results never pass as a run.
- Invocation credential (bounded residual exposure — documented): a
  runtime `credential_ref` resolves to the activation value. The
  launcher writes it as `apiKey` in a per-run `console.properties`
  file and invokes KRE with `-propertiesFile=<absolute path>` plus a
  dedicated Eclipse `-data` workspace. The key is deliberately absent
  from child argv because Katalon records launcher argv into the
  workspace `.metadata/.log` (group/other-readable in the default
  tmpdir layout). **Residual exposure:** `console.properties` must
  exist while the engine reads/runs; it is confined to a per-run
  0700 POSIX directory (or restricted Windows ACL) inside the staged
  execution workspace, is removed after engine exit, is never copied
  into artifacts, and abandoned workspace cleanup removes the per-run
  execution workspace. Hard-killed launchers can leave that same-account
  file until the backstop cleanup. Values remain redacted from
  `kre-invocation.log`, stdout/stderr, artifacts, audit, Git export,
  and UI.
- Status: mechanics proven vs. fixture executable
  (`tests/test_pipeline.py`); **real KRE CLI/flags/exit codes
  unverified** — pending a licensed operator binary.

## Git — `testorchestrator/gitsync.py` + `git_backend.py` (Dulwich default)

- Source bindings: clone/fetch into `instance/bindings/<id>`; read-only
  index (case/suite listing); no code execution, no auto submodules.
- Destination export: `git_export_repo` setting; layout under
  `TestOrchestrator/projects/<pid>/{suites,plans,releases,executions/<id>}`
  with snapshot/summary/results/reporting.json + `evidence/<kind>/`.
- Export whitelist: junit/log/screenshot/html only — no secrets, users,
  sessions, keys, licences, live DB, HAR/video/debug captures. Checksum
  re-verified on copy; clean-tree commits are no-ops.
- Auth: `git_export_credential_ref`/binding `credential_ref` resolve via
  SecretRef; HTTPS/SSH remote transports unverified (local paths tested).

## Secrets — `testorchestrator/secrets_store.py`

- Fernet (cryptography lib) encryption; key file `TO_SECRET_KEY_FILE`
  (default `instance/secret.key`, 0600) outside the DB. Names/kinds/meta in
  DB only — values never in settings/snapshots/audit/Git.
