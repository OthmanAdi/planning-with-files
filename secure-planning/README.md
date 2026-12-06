# Secure planning profile (experimental)

V6 adds [independent audit export and S3 Object Lock retention](V6.md). V7 adds [manifest-pinned installation and fixed-scope MCP integration](V7.md). V8 adds [adversarial regression coverage and deployment security review](SECURITY_REVIEW.md). External infrastructure and independent review remain required.

V5 adds an independent GitHub Actions evidence verifier and Ed25519 signing CLI. See [V5 setup, policy and evidence boundaries](V5.md). No signing keys belong in CI.

V4 adds an authenticated local witness and an offline command runner. See [V4 setup and limitations](V4.md). This document describes the underlying V3 registry and its manual protocol; prefer the V4 online entry point for routine mutations.

The profile requires Linux, Python 3.10+, and trusted system OpenSSL 3 at
`/usr/bin/openssl`. The controller requires SQLite 3.33 or later in Python's
`sqlite3` module.
Creating plans requires libc and a filesystem supporting Linux
`renameat2(RENAME_NOREPLACE)` so an initialized plan can be published atomically.
This optional profile runs separately from the upstream plugin and has no
automatic hooks or transcript replay. The planning tools and offline runner
work locally. CI verification contacts GitHub and archive uploads contact S3.
Preserve upstream MIT attribution.

## Trust boundaries

- Agent: three untrusted Markdown files, explicit plan ID, private files,
  descriptor-relative I/O, bounded reads, compare-and-swap writes.
- Controller operator: non-root UID, private SQLite state outside the workspace,
  trusted executable and ancestors. Never expose this UID or state to the agent.
- Three independent signers: scope approver, CI verifier, final reviewer. Each
  has its own Ed25519 private key on a trusted machine. Enroll authenticated
  public keys out of band; never place private keys in the repository, PR CI,
  planning files, agent environment, controller or witness state.
- Witness: a separate trusted UID or machine with private, independently backed
  up state. It tracks the latest checkpoint and one pending reservation per job.
  Controller responses and witness checkpoints must travel via an authenticated
  operator-controlled channel.
- External enforcement: OS sandbox, network permissions and independent CI
  remain mandatory. A signature authenticates a signer, not the truth of a claim.

The controller signs no receipts itself. Each receipt binds repository identity,
scope digest, required checks, job/run identity, generation, nonce, previous
audit head, key fingerprints and expiry. Verification also binds the tested
revision, CI reference and artifact digest. Completion requires the distinct
reviewer's signature. Accepted signed payloads and signatures are retained in
transactional audit records. Audit records are hash-linked, with a bounded
maximum generation. An external checkpoint is required for every mutation and
challenge, and stale generations/heads are refused.

**Limits:** the witness is operator-mediated, not a network service or automatic
authorization broker. The controller compares the supplied expected head; it
does not query or authenticate the witness directly. Never substitute the local
controller status for a fresh independent witness reservation. Rollback of both
registries, a compromised operator or signer, or bypass of this procedure is
not prevented. Audit chaining detects inconsistency and rollback relative to a
retained external anchor; it is not immutable external storage. Same-UID
adversaries, root, and prompt injection require independent controls. Do not
activate upstream hooks alongside this profile.

## Agent setup

Install only the reviewed, pinned skill directory into a supported skill location
or an administrator-owned read-only location. Select the skill explicitly and
supply the installed script path, workspace and plan ID.

    /usr/bin/python3 -I -B /opt/secure-planning/skill/scripts/secure_plan.py \
        --workspace /srv/work/odoo --plan-id migration-01 init

Use status for hashes/sizes and read task_plan.md for an explicit read. Update:

    /usr/bin/python3 -I -B /opt/secure-planning/skill/scripts/secure_plan.py \
        --workspace /srv/work/odoo --plan-id migration-01 \
        write task_plan.md --expect "$LAST_OBSERVED_SHA256" < new-plan.md

Only the three Markdown filenames are accepted. Directories must be 0700 and
files 0600. Incompatible or partially initialized upstream plans are refused.

## Migration and enrollment

Breaking change: v1 and v2 databases are refused. Archive them securely, start
fresh v3 controller and witness directories, re-register and re-approve active
jobs. Do not convert previous unsigned or two-role history into three-role history.

On the separate controller operator account:

    /usr/bin/python3 -I -c 'import sqlite3, sys; sys.exit(0 if sqlite3.sqlite_version_info >= (3, 33, 0) else "SQLite 3.33 or later required")' || exit 1
    umask 077
    state="$HOME/.local/state/secure-planning-v3"
    install -d -m 0700 "$state"
    pwf() {
        /usr/bin/python3 -I -B /opt/secure-planning/controller.py --state-dir "$state" --id migration-01 "$@"
    }

Each signer generates its own key on its trusted machine, ideally in a protected
key store:

    umask 077
    /usr/bin/openssl genpkey -algorithm ED25519 -out signer.pem
    /usr/bin/openssl pkey -in signer.pem -pubout -outform DER -out signer.der

Only authenticated public DER keys are imported into the controller directory.
Review the exact approved-scope document and enroll the three distinct keys:

    scope=$(sha256sum approved-scope.json | cut -d' ' -f1)
    pwf register --repo github.com/example/project --scope-sha256 "$scope" \
        --check unit --check security --approver-key "$state/approver.der" \
        --verifier-key "$state/verifier.der" --reviewer-key "$state/reviewer.der" > registered.json

On the independent witness account, create a separate private directory and
define this helper:

    umask 077
    witness_state="$HOME/.local/state/secure-planning-witness"
    install -d -m 0700 "$witness_state"
    witness() {
        /usr/bin/python3 -I -B /opt/secure-planning/checkpoint.py --state-dir "$witness_state" \
            --repo github.com/example/project --id migration-01 "$@"
    }

Transfer registered.json over an authenticated channel and enroll exactly once:

    witness enroll < registered.json

## Reserved transition protocol

Repeat this sequence for **every** mutation (approve, start, submit, verify,
complete, reject, block, resume, cancel):

1. Obtain the current independent witness state with witness get.
2. Reserve the exact action against that witness head:

       witness reserve --action approve --expect-head "$WITNESS_HEAD"

   Retain the returned generation and head. A second reservation is refused
   until the pending one is committed. Do not use an old response.
3. On the controller, compare the expected generation/head with the fresh
   reservation. For signed actions, generate the challenge against that pair.

       pwf challenge approve --expect "$GEN" --expect-head "$HEAD" > "$state/approval.json"

   The approver reviews the actual scope, identity and key fingerprints before
   signing the exact challenge bytes on their trusted machine:

       /usr/bin/openssl pkeyutl -sign -inkey signer.pem -rawin -in approval.json -out approval.sig

   Transfer the detached signature through the trusted channel and apply:

       pwf approve --expect "$GEN" --expect-head "$HEAD" \
           --receipt "$state/approval.json" --signature "$state/approval.sig" > approved.json

4. Transfer the authenticated controller response to the witness and commit it:

       witness commit < approved.json

   The witness requires the exact reserved action, identical run identity,
   contiguous next generation, and matching previous head. Only then does
   it release the reservation.

For unsigned transitions use the same reserve/commit procedure; no receipt is
needed, but the expected generation/head are mandatory:

    pwf start --expect "$GEN" --expect-head "$HEAD"
    pwf submit --expect "$GEN" --expect-head "$HEAD" --revision "$TESTED_COMMIT"

Use a fresh reservation for each command. For verify, after independent CI,
generate a challenge that binds the actual reviewed artifact:

    pwf challenge verify --expect "$GEN" --expect-head "$HEAD" \
        --ci-run "$CI_RUN_REFERENCE" --artifact-sha256 "$CI_ARTIFACT_SHA256" > "$state/evidence.json"

The payload contains expected passed claims, not measured results. The verifier
must independently inspect the exact tested revision, workflow, run, all
required checks and artifact digest before signing. Apply verify with its
receipt and signature, then commit the witness transition.

For complete, reserve a new transition, generate the completion challenge and
obtain the distinct reviewer's signature after reviewing the evidence:

    pwf challenge complete --expect "$GEN" --expect-head "$HEAD" > "$state/completion.json"
    pwf complete --expect "$GEN" --expect-head "$HEAD" \
        --receipt "$state/completion.json" --signature "$state/completion.sig"

Commit the resulting controller response to the witness.

If interrupted while a reservation is pending, stop. Do not reset, enroll again,
replay a mutation or restore a checkpoint automatically. Reconcile the
authenticated controller response, retained audit records and external witness
history under independent human supervision. A valid committed successor can be
submitted to the pending witness; otherwise leave the reservation blocked until
the discrepancy has been independently investigated. No automatic abort is
provided.

Check the local chain against a retained independent anchor:

    pwf audit --anchor "$WITNESS_HEAD"

A successful audit shows that the anchor occurs in the verified local hash chain.
For a new mutation use the current reserved head, not an older valid anchor.
Completed and cancelled jobs are terminal. Changing scope, repository or keys
requires a new job ID and enrollment.

## Validation

Run the tests as a non-root Linux user:

    test "$(id -u)" -ne 0
    /usr/bin/python3 -I -B -m unittest discover -s secure-planning/tests -v

The controller suite covers role separation, key pinning, signed lifecycle,
invalid signatures and claims, expiry, replay, concurrent consumption, unsafe
paths, old schema rejection, audit tampering and rollback against a retained
checkpoint. The witness tests cover enrollment, pending reservations, monotonic
successors, stale checkpoints and unsafe database paths. These use disposable
local keys and synthetic test data.

## Residual deployment requirements

Provision the separate UIDs and approved rootfs, a reviewed release manifest
and host tool policy, an independently controlled CI verifier and protected
verification branches, and a separately administered S3 Object Lock bucket.
Run the live smoke tests described in V5–V7. The archive path can verify S3
COMPLIANCE retention, but no bucket or credentials are provisioned by this
repository. The MCP adapter is not a restriction on other host tools. HSM/KMS,
aggregate cgroup/disk quotas, broader host/architecture coverage, independent
penetration testing and an operational audit remain outside the validated
profile. See [security review](SECURITY_REVIEW.md).
