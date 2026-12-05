# Secure planning profile v2 (experimental)

Linux, Python 3.10+, and the trusted system OpenSSL 3 executable at
`/usr/bin/openssl`. The optional profile is separate from the upstream plugin.
It has no automatic hooks, transcript replay, or network requests. The agent
tool uses only Python's standard library; the controller invokes OpenSSL to
verify Ed25519 signatures. Preserve upstream MIT attribution.

## Trust boundaries

- Agent: three untrusted Markdown files, explicit plan ID, private files,
  descriptor-relative I/O, bounded reads, compare-and-swap writes.
- Operator: private SQLite state outside the workspace, owned by a separate
  trusted UID. Keep the executable and its ancestors under administrative
  control. Do not expose the operator directory or identity to the agent.
- Approver: private Ed25519 key for approving scope and final completion.
- Verifier: different private Ed25519 key for signing independently verified CI
  results. Keep both keys outside the operator registry and agent environment.
  Authenticate the public keys out of band before enrollment. Never put signing
  keys in PR workflows, the repo, agent tool output, or planning files.
- Enforcement: OS sandbox, network permissions and CI are external. A receipt
  signature authenticates the enrolled signer, not the truth of a test claim.
  The verifier must independently inspect the exact tested revision, required
  checks, CI run reference, artifact digest, and scope before signing.

The controller refuses unsigned receipts, unexpected fields, incorrect keys,
invalid transitions, stale generations, expired signatures, and cross-job or
cross-attempt replay against intact registry state. A nonce is rotated after
each successful mutation. A restored database can restore old nonces; rollback
resistance requires an independent monotonic witness and is not implemented.
Audit rows record receipt digests, not immutable external evidence. Retain
signed payloads and signatures outside the registry for independent audit.
Same-UID adversaries, root, compromised signers and prompt injection require
independent controls. Do not activate upstream hooks alongside this profile.

## Agent setup

After reviewing a pinned commit, install only the skill directory into a
supported agent skill location, or an administrator-owned read-only location.
Select the skill explicitly and provide the installed script path, workspace
and plan ID. Example:

    /usr/bin/python3 -I -B /opt/secure-planning/skill/scripts/secure_plan.py \
        --workspace /srv/work/odoo --plan-id migration-01 init

Use status for hashes/sizes, and read task_plan.md to read explicitly. Update:

    /usr/bin/python3 -I -B /opt/secure-planning/skill/scripts/secure_plan.py \
        --workspace /srv/work/odoo --plan-id migration-01 \
        write task_plan.md --expect "$LAST_OBSERVED_SHA256" < new-plan.md

Only the three Markdown filenames are accepted. Directories must be 0700
and files 0600. Existing upstream plans with incompatible permissions or
missing readiness markers are refused. Do not silently adopt a partial plan.

## Operator workflow

**Breaking change from v1:** unsigned approvals and evidence are no longer
accepted. Existing v1 registries are refused; archive them securely and create
a new v2 directory. Re-register and re-approve each active job. Do not convert
unsigned history into signed history automatically.

Run the controller as the operator, not as the agent:

    umask 077
    state="$HOME/.local/state/secure-planning-v2"
    install -d -m 0700 "$state"
    control=/opt/secure-planning/controller.py
    pwf() {
        /usr/bin/python3 -I -B "$control" --state-dir "$state" --id migration-01 "$@"
    }

Each signer generates an Ed25519 key on its own trusted machine, ideally using
a protected key store. Example for a file-based key on that machine:

    umask 077
    /usr/bin/openssl genpkey -algorithm ED25519 -out signer.pem
    /usr/bin/openssl pkey -in signer.pem -pubout -outform DER -out signer.der

Only the authenticated public DER keys are imported by the operator as
`$state/approver.der` and `$state/verifier.der`. Private keys stay with signers.
The public keys are pinned in the database per job. They must differ.

    scope=$(sha256sum approved-scope.json | cut -d' ' -f1)
    pwf register --scope-sha256 "$scope" --check unit --check security \
        --approver-key "$state/approver.der" --verifier-key "$state/verifier.der"

Review the actual scope document and key fingerprints. Generate the canonical
approval payload (default expiry 900 seconds; maximum 3600 seconds):

    pwf challenge approve > "$state/approval.json"

Send the payload to the approver through a trusted channel. The approver reviews
it against the actual scope, then signs the exact bytes on their trusted machine:

    /usr/bin/openssl pkeyutl -sign -inkey signer.pem -rawin \
        -in approval.json -out approval.sig

Import the resulting detached signature under the private state directory:

    pwf approve --expect 0 --receipt "$state/approval.json" \
        --signature "$state/approval.sig"
    pwf start --expect 1
    pwf submit --expect 2 --revision "$TESTED_COMMIT"

Run CI independently, using an immutable revision and an independently
controlled workflow. Compute the digest of the reviewed CI evidence artifact,
then prepare a verification payload:

    pwf challenge verify --ci-run "$CI_RUN_REFERENCE" \
        --artifact-sha256 "$CI_ARTIFACT_SHA256" > "$state/evidence.json"

The payload contains expected `passed` claims, not measured test results.
The verifier must verify every required check and artifact independently
before signing the exact evidence.json bytes using its distinct private key.
Do not blindly sign generated challenges. Import evidence.sig and run:

    pwf verify --expect 3 --receipt "$state/evidence.json" \
        --signature "$state/evidence.sig"
    pwf challenge complete > "$state/completion.json"

The approver reviews the verified revision and evidence digest, signs
completion.json, and returns completion.sig:

    pwf complete --expect 4 --receipt "$state/completion.json" \
        --signature "$state/completion.sig"

Use status for the current generation. Every mutation requires --expect.
The controller also supports reject, block, resume, and cancel. Rejection
invalidates the previous submission and verification nonce. Completed and
cancelled jobs are terminal. Changing scope or keys requires a new job ID.

## Validation

    /usr/bin/python3 -I -B -m unittest discover -s secure-planning/tests -v

The v2 controller has 13 adversarial tests covering the signed lifecycle,
distinct roles, key pinning, missing or invalid signatures, tampered claims,
expiry, replay, concurrent consumption, legacy databases, and unsafe paths.
The six existing data-plane tests remain. The tests use disposable local
keys; they never use production credentials. Full upstream regression and
host integration tests remain necessary.

## Deferred work

Independent monotonic rollback witness, externally immutable audit storage,
trusted CI signing service integration, system-level sandbox and network
policy enforcement, a reviewed installer, secret scanning, fuzzing, and
end-to-end host integration. No claim of production readiness is made.
