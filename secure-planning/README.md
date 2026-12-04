# Secure planning profile (experimental)

This opt-in profile targets Linux and Python 3.10+. It is separate from the
upstream plugin so installations do not silently acquire new executable hooks.
It uses only the Python standard library and does not run subprocesses or make
network requests. Preserve the upstream MIT license and attribution.

## Trust boundary

- **Agent data plane:** the three Markdown files, including every instruction-like
  string, are untrusted. The tool uses explicit plan IDs, private files,
  descriptor-relative I/O, bounded UTF-8 reads, stable locks, and compare-and-swap
  replacement. Status returns hashes and byte counts only; read is deliberate.
- **Operator control plane:** a transactional SQLite lifecycle registry holds the
  approved scope digest, check IDs, submitted revision, evidence digest and audit
  transitions. Keep it outside the workspace with mode 0700 under a distinct
  trusted UID. Keep its executable and all ancestor directories under trusted
  administrative control. Never mount the control directory into an agent
  sandbox or give the agent the operator's UID/credentials.
- **External enforcement:** use an OS sandbox and CI controlled independently of
  the workspace. The registry does not enforce filesystem/network scope, launch
  tests, authenticate CI, sign evidence, or authorize deployment. It verifies
  state transitions and the shape and binding of an operator-imported receipt.
  The operator must independently verify receipt provenance and the exact
  tested commit. Never import an agent-authored receipt as trusted evidence.
- Advisory locks protect cooperating writers, not a malicious process running
  with the same UID; neither hashes nor JSON framing eliminate prompt injection.
  Back up trusted state securely. Audit rows are transactional, not tamper-proof
  against the trusted operator. Root and compromised operator accounts are out
  of scope. Do not install or run the upstream hooks for this profile.

## Agent setup

After independent review of a pinned commit, install the **skill** directory
to your agent's supported skills directory, or a read-only administrator-owned
location for the agent. Do not let an agent modify its installed skill.
For Codex CLI or Claude Code, select the skill explicitly and provide the
installed script path, workspace, and plan ID. Example (replace paths):

    /usr/bin/python3 -I -B /opt/secure-planning/skill/scripts/secure_plan.py \
        --workspace /srv/work/odoo --plan-id migration-01 init

Use status to inspect hashes and sizes; use read task_plan.md to read explicitly.
To update, prepare the new contents in a sandbox file and run:

    /usr/bin/python3 -I -B /opt/secure-planning/skill/scripts/secure_plan.py \
        --workspace /srv/work/odoo --plan-id migration-01 \
        write task_plan.md --expect "$LAST_OBSERVED_SHA256" < new-plan.md

Only the three Markdown filenames are accepted. Each plan is private (0700),
its files are 0600, and existing upstream planning directories with different
permissions or missing readiness markers are refused. Use a fresh workspace
or a reviewed migration; do not silently chmod or adopt an old plan. A partial
initialization without its readiness marker requires operator inspection.

## Operator workflow (separate trusted account)

Install controller.py into an operator-controlled location outside the agent's
writable paths. Create a private state directory on a local filesystem:

    install -d -m 0700 "$HOME/.local/state/secure-planning"

The operator reviews a separate scope document (allowed actions and acceptance
criteria), records its SHA-256, and specifies the required CI checks. The digest
identifies a scope; the sandbox must actually enforce it. For example:

    state="$HOME/.local/state/secure-planning"
    control=/opt/secure-planning/controller.py
    scope=$(sha256sum approved-scope.json | cut -d' ' -f1)
    /usr/bin/python3 -I -B "$control" --state-dir "$state" --id migration-01 register --scope-sha256 "$scope" --check unit --check security
    /usr/bin/python3 -I -B "$control" --state-dir "$state" --id migration-01 approve --expect 0 --scope-sha256 "$scope"
    /usr/bin/python3 -I -B "$control" --state-dir "$state" --id migration-01 start --expect 1

After work is submitted, the operator records the exact immutable commit:

    /usr/bin/python3 -I -B "$control" --state-dir "$state" --id migration-01 submit --expect 2 --revision "$TESTED_COMMIT"

From independently controlled CI, obtain the results for this exact scope and
revision. Import the reviewed receipt as an operator-owned regular file inside
the private state directory (not a link). Its schema is:

    {"scope_sha256":"<64 lowercase hex>","revision":"<40 or 64 lowercase hex>","checks":{"unit":"passed","security":"passed"}}

This is a schema illustration, not evidence. The operator verifies provenance
before running verify. A missing check, failed check, changed scope/revision,
duplicate JSON key, or stale generation is rejected.

    /usr/bin/python3 -I -B "$control" --state-dir "$state" --id migration-01 verify --expect 3 --receipt "$state/evidence.json"

After independent review of the revision and evidence, complete with the same
revision and evidence digest returned by verify:

    /usr/bin/python3 -I -B "$control" --state-dir "$state" --id migration-01 complete --expect 4 --revision "$TESTED_COMMIT" --evidence-sha256 "$REVIEWED_EVIDENCE_SHA256"

The controller also supports status, reject, block, resume, and cancel. Every
mutation after register requires the last generation via --expect. Completed and
cancelled jobs are terminal. A rejected verification returns to executing and
clears the submitted revision/evidence. Use a new ID to approve a changed scope.

## Tests

    python3 -I -B -m unittest discover -s secure-planning/tests -v

The eight profile tests were run locally under Python 3.13.5 on Linux, both as
the container's root and as the unprivileged test account; both runs passed.
The exact Python and test blobs were checked against their Git blob hashes.
This is not a two-UID sandbox integration test, a penetration test, or a review
of the full upstream distribution. The fork's upstream regression tests and
host integration still require CI.

## Deferred work

A trusted sandbox launcher, CI receipt signatures/provenance, separate reviewer
identities, external immutable audit storage, automated secret scanning,
fuzzing, and an end-to-end least-privilege Codex/Claude deployment are not
implemented. No claim of production readiness is made.
