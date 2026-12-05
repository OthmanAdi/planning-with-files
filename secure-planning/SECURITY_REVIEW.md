# V8 — security review and deployment gates

This is a maintainer review of the opt-in Linux secure profile, not an
independent pentest, a security certification, or a claim about all upstream
plugins and hosts. The fork retains upstream compatibility and the upstream
plugin remains a separate, larger trust surface.

## Threat model and enforced controls

| Threat | Implementation | Residual exposure / gate |
|---|---|---|
| Malicious repository instructions | No upstream hooks or replay in secure profile; notes/results marked untrusted | Models can still follow injected instructions; enforce tool policy outside the model |
| Path traversal, symlinks, hardlinks, special files | Descriptor-relative bounded I/O, ownership and mode validation; pinned paths and workspace inode preflight | Same-UID malicious processes and kernel attacks are outside this protection |
| Lost updates and concurrent writers | Locking, CAS hashes, SQLite transactions, witness reservations | Crashes after reservation require explicit reconciliation |
| Forged approval or completion | Distinct Ed25519 approver/verifier/reviewer; pinned keys, scoped receipts | Compromised signer, weak approval procedure, or malicious trusted operator |
| Replay and controller rollback | Nonce/generation, audit chain, live UID-authenticated witness | Simultaneous rollback/compromise of witness and controller; trusted operator can use low-level CLI |
| Forged CI metadata | Independent TLS GitHub API lookup, immutable revision/attempt, reviewed pins, job/step checks | Malicious test harness, runner, workflow semantics; live test and branch protection required |
| Audit alteration/deletion | Independently checked chain and receipts, content-addressed S3 COMPLIANCE version readback; private-bucket and AES256 checks | Real WORM deployment, independent receipts and backup/retention governance required |
| Host command or credential exposure | Rootless offline Bubblewrap, namespaces, seccomp, no inherited env/fds, bounded output | Not a complete kernel sandbox or aggregate resource quota; host-native tools are not confined by MCP |
| Secret persistence in notes | High-confidence credential hints refused before CAS writes | Heuristic, not DLP; encoded or novel secrets may evade checks; sandbox code can write notes directly |
| Supply-chain substitution | Root-owned immutable release dirs, independently pinned SHA-256 allowlist, atomic no-overwrite install | Trusted bootstrap/manifest provenance and trusted distro packages are operator responsibilities |
| Agent interface abuse | Fixed config UID, narrow MCP methods, bounded input, strict arguments, no privileged tools | Model/host policy still required; protocol integration is not tested with every client |
| Resource exhaustion | File/frame/argv limits, timeout, seccomp, SQLite/witness bounds | Aggregate cgroup, filesystem quota and adversarial load testing remain necessary |

The planning writer blocks high-confidence private-key markers, common token
prefixes and URL-embedded credentials. It does not echo matched values.
Refusal is deliberately conservative; redact the note rather than bypass it.
Never treat this heuristic as an exhaustive secret scanner or substitute for
credential isolation, repository scanning, incident response and revocation.

## Validation strategy

- Linux non-root unit tests: signed controller, checkpoint and CI evidence
  verifier; archive verification against real disposable signatures; stale
  anchor, tampered receipts/artifacts and mocked S3 version/retention failures.
- Deterministic seeded mutation coverage: 80 byte mutations of an anchored
  bundle and 500 malformed MCP tool calls; additional strict schema, unsafe
  files, invalid digests and argument-boundary regressions. This is bounded
  mutation/property testing, not coverage-guided fuzzing or a fuzzing campaign.
- Ephemeral root test harness: distinct non-root controller/witness identities,
  actual namespaces and seccomp, hardlink/FIFO/socket/foreign-inode refusal,
  plus real root-owned release install and
  non-root MCP plan and sandbox invocation, secret-hint refusal, no overwrite.
- Upstream test matrix continues independently. A green workflow is not a
  production approval. CI must not receive production signing keys or cloud
  credentials. S3 API tests use a fake backend; no real bucket is touched.

## Mandatory deployment checklist

1. Protect master and the verification branch with independent reviewers,
   required checks, no force pushes and no direct agent writes. Ensure
   GitHub Actions and workflow permissions are independently controlled.
2. Review the exact installed commit, manifest and every script/dependency.
   Configure the OS, separate UIDs, restrictive directories, root-owned
   runtime, cgroups and disk quotas. Do not share host credentials.
3. Provision independent signer custody, a separate verifier and witness,
   restricted archive IAM and private versioned S3 Object Lock. Verify
   retention and exact-version readback using non-sensitive staging content.
   HSM/KMS-backed keys are recommended for high assurance; not implemented.
4. Run live V5 verification of an independently reviewed push run. Validate
   the actual Codex/Claude host policy and prove other tools cannot bypass
   the offline path. Confirm no secrets or production access.
5. Obtain external review, threat-model walkthrough, extended fuzzing,
   dependency/SBOM review and penetration testing of the actual deployment.
   Test crash/rollback recovery, retention and disaster recovery independently.
6. Only then approve production use under a documented scope and review cycle.

## Status

V1–V8 cover the intended code-level roadmap for the secure profile. External
AWS and IAM resources, branch rulesets, actual host permissions, external
review, hardware-backed signing, full supply-chain attestation, cgroup quotas
and operational monitoring are not provisioned by these changes. Windows,
non-selected adapters and upstream automatic hooks are not hardened to the
same level. No production-readiness or universal vulnerability-absence claim
is justified.
