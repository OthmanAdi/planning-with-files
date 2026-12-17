import { createHash } from "node:crypto";
import { closeSync, constants, fstatSync, lstatSync, openSync, readSync, readdirSync, realpathSync, statSync } from "node:fs";
import { basename, dirname, isAbsolute, join } from "node:path";

export type PlanScope = "scoped" | "root" | "none";

export interface PlanPaths {
	cwd: string;
	scope: PlanScope;
	selectionError?: "session-plan-ambiguous" | "invalid-root" | "invalid-plan-id" | "unsafe-plan" | "detached";
	planPath?: string;
	progressPath?: string;
	findingsPath?: string;
	planDir?: string;
	planId?: string;
	attestationCandidates: string[];
}

export const SESSION_PLAN_AMBIGUOUS_NOTICE =
	"[planning-with-files] Multiple plans are available. Set PLAN_ID=<slug> for this session; nothing injected.";

export interface PlanStatus extends PlanPaths {
	exists: boolean;
	// Digest of the same raw read used for the text and phase counts below.
	// Undefined means that the selected plan could not be read.
	planSha256?: string;
	// Keep the selected attestation binding even if the file later disappears.
	attestationPath?: string;
	closed: boolean;
	totalPhases: number;
	completePhases: number;
	invalidPhaseStructure?: boolean;
	uncheckedCompleteLine?: number;
	inProgressPhases: number;
	pendingPhases: number;
	firstLines50: string;
	headLines30: string;
	progressTail20: string;
}

// Check the opened file as well as the path. Do not follow links or read
// unbounded data from a repository before the user has approved a plan.
export function readRegularFile(path: string, limit = 4 * 1024 * 1024): Buffer {
	const before = lstatSync(path, { bigint: true });
	if (!before.isFile() || before.nlink !== 1n || before.size > limit) throw new Error("Invalid planning file");
	const fd = openSync(path, constants.O_RDONLY | (constants.O_NOFOLLOW ?? 0) | (constants.O_NONBLOCK ?? 0));
	try {
		const file = fstatSync(fd, { bigint: true });
		if (!file.isFile() || file.nlink !== 1n || file.dev !== before.dev || file.ino !== before.ino || file.size > limit) {
			throw new Error("Invalid planning file");
		}
		const bytes = Buffer.alloc(Number(file.size) + 1);
		let used = 0;
		while (used < bytes.length) {
			const count = readSync(fd, bytes, used, bytes.length - used, null);
			if (!count) break;
			used += count;
		}
		if (used !== Number(file.size)) throw new Error("Planning file changed during read");
		return bytes.subarray(0, used);
	} finally {
		closeSync(fd);
	}
}

function selectAttestationPath(candidates: string[]): string | undefined {
	for (const candidate of candidates) {
		try {
			lstatSync(candidate);
			return candidate;
		} catch (error) {
			// Only absence allows a fallback. Permission or other lookup errors
			// retain this candidate so verification fails closed on its read.
			if ((error as NodeJS.ErrnoException).code !== "ENOENT") return candidate;
		}
	}
	return undefined;
}

// Wall-clock times inside the injected progress tail move on every fire, so the
// bytes after them stop matching a cached prefix. The shell hooks have flattened
// them since v2.40; this is the same substitution, kept equivalent to the sed -E
// expression in scripts/inject-plan.sh so every route emits identical bytes for
// identical input. Matters most in parity mode, which re-sends the tail each turn.
export function normalizeWallClock(text: string): string {
	return text
		.replace(/T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z/g, "T00:00:00Z")
		.replace(/T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?([+-][0-9]{2}:[0-9]{2})/g, "T00:00:00$2");
}

// Same shape as the sh resolver's slug_is_valid: first char [A-Za-z0-9_],
// rest [A-Za-z0-9._-]. Blocks traversal tokens (no separators), hidden names,
// and whitespace before any path is built; keeps Pi resolution in lockstep
// with resolve-plan-dir.sh on the same trees.
const SLUG_RE = /^[A-Za-z0-9_][A-Za-z0-9._-]*$/;

type SessionIsolationState = "absent" | "armed" | "invalid";

function sessionIsolationState(cwd: string): SessionIsolationState {
	try {
		const sessions = lstatSync(join(cwd, ".planning", "sessions"));
		return sessions.isDirectory() && !sessions.isSymbolicLink() ? "armed" : "invalid";
	} catch (error) {
		return (error as NodeJS.ErrnoException).code === "ENOENT" ? "absent" : "invalid";
	}
}

function isSessionIsolationArmed(cwd: string): boolean {
	return sessionIsolationState(cwd) === "armed";
}

function isValidSlug(id: string): boolean {
	return SLUG_RE.test(id) && !(process.platform === "win32" && id.endsWith("."));
}

function entryInfo(path: string) {
	return lstatSync(path, { throwIfNoEntry: false });
}

function inPlanningDirectory(path: string): boolean {
	const parent = basename(dirname(path));
	return (process.platform === "win32" ? parent.toLowerCase() : parent) === ".planning";
}

const ANCHOR_WALK_CAP = 10;

// The Pi session cwd follows the live shell, so an agent that cd's into a
// subdirectory used to lose the project's plan entirely: resolution found
// nothing, recitation went dark, and the "No task_plan.md found" warning
// fired on every write/edit (#208). Anchor resolution walks parents until a
// directory carries planning state (.planning/ or task_plan.md). A .git
// boundary without planning state, or the depth cap, stops the walk so a
// plan outside the repository can never leak into the session. Exported so
// runtime consumers that take a directory (attachment gate, mode config,
// script cwds) resolve from the same anchor as the plan itself.
export function resolveAnchor(cwd: string): string | undefined {
	const pin = process.env.PWF_PLAN_ROOT;
	if (pin) {
		// Explicit local project pins may be intentional junctions. Resolve
		// these once, then refuse links inside the planning namespace.
		const local = (path: string) => isAbsolute(path) && !/^[/\\]{2}/.test(path) &&
			(process.platform !== "win32" || /^[A-Za-z]:[\\/]/.test(path));
		if (!local(pin)) return undefined;
		try {
			const root = realpathSync(pin);
			return local(root) && !inPlanningDirectory(root) && statSync(root).isDirectory() ? root : undefined;
		} catch {
			return undefined;
		}
	}

	let dir = cwd;
	for (let depth = 0; depth < ANCHOR_WALK_CAP; depth++) {
		const parent = dirname(dir);
		try {
			// A cd into .planning/<id> must not turn a named task into a
			// legacy root plan, bypassing selection and attachment checks.
			if (inPlanningDirectory(dir)) return entryInfo(join(dir, ".git")) ? undefined : dirname(parent);
			if (entryInfo(join(dir, ".planning")) || entryInfo(join(dir, "task_plan.md"))) return dir;
			if (entryInfo(join(dir, ".git")) || parent === dir) return cwd;
		} catch {
			return undefined;
		}
		dir = parent;
	}
	return cwd;
}

export function resolvePlanPaths(sessionCwd: string, session?: { id?: string }): PlanPaths {
	const cwd = resolveAnchor(sessionCwd);
	const none = (selectionError?: PlanPaths["selectionError"]): PlanPaths => ({
		cwd: cwd ?? sessionCwd, scope: "none", selectionError, attestationCandidates: [],
	});
	if (!cwd) return none("invalid-root");
	const planRoot = join(cwd, ".planning");
	const selected = (planDir: string, scope: "scoped" | "root"): PlanPaths => ({
		cwd, scope,
		...(scope === "scoped" ? { planDir, planId: basename(planDir) } : {}),
		planPath: join(planDir, "task_plan.md"),
		progressPath: join(planDir, "progress.md"),
		findingsPath: join(planDir, "findings.md"),
		attestationCandidates: [
			...(scope === "scoped" ? [join(planDir, ".attestation")] : []),
			join(cwd, ".plan-attestation"),
		],
	});

	try {
		const planning = entryInfo(planRoot);
		if (planning && !planning.isDirectory()) return none("unsafe-plan");
		if (session && !isSessionAttached(cwd, session.id)) return none("detached");
		const planId = process.env.PLAN_ID;
		if (planId) {
			// A rejected selector must never switch to a different task.
			if (!isValidSlug(planId)) return none("invalid-plan-id");
			const candidate = join(planRoot, planId);
			if (!entryInfo(candidate)?.isDirectory() || !entryInfo(join(candidate, "task_plan.md"))?.isFile()) {
				return none("invalid-plan-id");
			}
			return selected(candidate, "scoped");
		}

		// A shared .active_plan or the most recent edit cannot identify a
		// session's task. As in resolve-plan-dir.sh, the legacy root counts
		// against the named plan only when session isolation is armed.
		const rootPlan = entryInfo(join(cwd, "task_plan.md"));
		let only: string | undefined;
		if (planning) {
			for (const entry of readdirSync(planRoot, { withFileTypes: true })) {
				if (!entry.isDirectory() || !isValidSlug(entry.name)) continue;
				const candidate = join(planRoot, entry.name);
				const file = entryInfo(join(candidate, "task_plan.md"));
				if (!file) continue;
				if (!file.isFile()) return none("unsafe-plan");
				if (only || (rootPlan && isSessionIsolationArmed(cwd))) return none("session-plan-ambiguous");
				only = candidate;
			}
		}
		if (only) return selected(only, "scoped");
		if (rootPlan) return selected(cwd, "root");
		return none();
	} catch {
		// Unknown directory contents are not evidence of an unambiguous plan.
		return none("unsafe-plan");
	}
}

// Markdown uses four-column tab stops when locating a list item's content.
function afterWhitespace(spaces: string, startColumn = 0): number {
  let column = startColumn
  for (const char of spaces) column += char === "\t" ? 4 - column % 4 : 1
  return column
}

// Called only for visible Markdown, after fenced code and blockquotes are excluded.
function stripHtmlComments(line: string): { text: string; open: boolean } {
  const tokens = /\\.|`+|<!--/g
  let codeTicks = 0
  let from = 0
  let text = ""
  for (let token; (token = tokens.exec(line));) {
    if (token[0][0] === "`") {
      if (codeTicks === 0) codeTicks = token[0].length
      else if (token[0].length === codeTicks) codeTicks = 0
    } else if (token[0] === "<!--" && codeTicks === 0) {
      text += line.slice(from, token.index) + " "
      const close = line.indexOf("-->", tokens.lastIndex)
      if (close < 0) return { text, open: true }
      from = tokens.lastIndex = close + 3
    }
  }
  return { text: text + line.slice(from), open: false }
}

function planPhases(text: string) {
  const phases: { heading: string; statuses: string[]; firstUncheckedLine?: number }[] = []
  let phase: (typeof phases)[number] | null = null
  const listColumns: number[] = []
  let fence: RegExp | undefined
  let fenceBase = 0
  let malformedHeading = false
  let inComment = false
  for (const [index, rawLine] of text.replace(/^\uFEFF/, "").split(/\r?\n/).entries()) {
    let line = rawLine
    if (inComment) {
      const close = line.indexOf("-->")
      if (close < 0) continue
      inComment = false
      line = line.slice(close + 3)
    }
    const spaces = line.match(/^[ \t]*/)![0]
    const content = line.slice(spaces.length)
    if (!content) continue
    const indent = afterWhitespace(spaces)
    if (fence && indent >= fenceBase) {
      if (indent <= fenceBase + 3 && fence.test(content)) fence = undefined
      continue
    }
    // A nonblank outdent also ends a fenced block nested in a list.
    fence = undefined
    while (listColumns.length && listColumns[listColumns.length - 1] > indent) listColumns.pop()
    const base = listColumns[listColumns.length - 1] ?? 0
    if (indent > base + 3 || content.startsWith(">")) continue

    // A marker may start at most three spaces inside its containing block.
    // Four spaces relative to the list's content column start a code sample.
    let block = content
    let blockBase = base
    let markerColumn = indent
    let inListItem = false
    while (block) {
      const item = block.match(/^([-+*]|[0-9]{1,9}[.)])([ \t]+|$)/)
      if (!item) break
      inListItem = true
      const afterMarker = markerColumn + item[1].length
      const padding = afterWhitespace(item[2], afterMarker) - afterMarker
      blockBase = afterMarker + (padding > 0 && padding <= 4 ? padding : 1)
      listColumns.push(blockBase)
      block = padding > 4 ? "" : block.slice(item[0].length)
      markerColumn = blockBase
    }
    if (!block) continue
    const marker = block.match(/^(`{3,}|~{3,})/)
    if (marker && (marker[1][0] !== "`" || !block.slice(marker[0].length).includes("`"))) {
      fence = new RegExp("^" + marker[1][0] + "{" + marker[1].length + ",}[ \\t]*$")
      fenceBase = blockBase
      continue
    }
    if (block.startsWith(">")) continue
    if (line.includes("<!--")) {
      const visible = stripHtmlComments(line)
      inComment = visible.open
      line = visible.text
    }
    if (/^ {0,3}#{1,3}(?:[ \t]|$)/.test(line)) listColumns.length = 0
    if (/^ {0,3}### Phase(?:[ \t]|$)/i.test(line)) {
      phase = { heading: line.trimStart().slice(4), statuses: [] }
      phases.push(phase)
    } else if (/^ {0,3}### Phase(?:[0-9:]|-[0-9])/i.test(line)) {
      malformedHeading = true
      phase = null
    } else if (/^ {0,3}#{1,3}(?:[ \t]|$)/.test(line)) phase = null
    if (phase) {
      if (phase.firstUncheckedLine === undefined && inListItem && /^\[ \](?:[ \t]|$)/.test(block)) {
        phase.firstUncheckedLine = index + 1
      }
      for (const match of line.matchAll(/\*\*Status:\*\*[ \t]+(pending|in_progress|complete)(?![A-Za-z0-9_])|\[(pending|in_progress|complete)\]/gi)) {
        phase.statuses.push((match[1] || match[2]).toLowerCase())
      }
    }
  }
  // Direct Markdown edits can close a phase with tasks still open. Count it
  // as active only when its declared status is unambiguous.
  let uncheckedCompleteLine: number | undefined
  for (const phase of phases) {
    if (phase.firstUncheckedLine !== undefined && phase.statuses.length === 1 && phase.statuses[0] === "complete") {
      phase.statuses[0] = "in_progress"
      uncheckedCompleteLine ??= phase.firstUncheckedLine
    }
  }
  return { phases, invalidStructure: fence !== undefined || malformedHeading, uncheckedCompleteLine }
}

export function readPlanStatus(cwd: string, session?: { id?: string }): PlanStatus {
	const paths = resolvePlanPaths(cwd, session);
	const empty = (): PlanStatus => ({
		...paths, exists: false, closed: false,
		totalPhases: 0, completePhases: 0, inProgressPhases: 0, pendingPhases: 0,
		firstLines50: "", headLines30: "", progressTail20: "",
	});
	if (!paths.planPath) return empty();

	const attestationPath = selectAttestationPath(paths.attestationCandidates);
	let planBytes: Buffer;
	let progressTail20 = "";
	try {
		planBytes = readRegularFile(paths.planPath);
		if (paths.progressPath && entryInfo(paths.progressPath)) {
			const progressLines = readRegularFile(paths.progressPath).toString("utf-8").split("\n");
			progressTail20 = normalizeWallClock(progressLines.slice(-20).join("\n"));
		}
	} catch {
		return { ...empty(), selectionError: "unsafe-plan", attestationPath };
	}
	const planSha256 = createHash("sha256").update(planBytes).digest("hex");
	const planContent = planBytes.toString("utf-8");
	const closed = /<!--\s*pwf:\s*closed\s*-->/i.test(planContent);
	const lines = planContent.split("\n");

	const { phases, invalidStructure, uncheckedCompleteLine } = planPhases(planContent);
	const total = phases.length;
	const count = (state: string) => phases.filter((p) => p.statuses.length === 1 && p.statuses[0] === state).length;
	const complete = count("complete");
	const inProgress = phases.filter((p) => p.statuses.includes("in_progress")).length;
	const pending = count("pending");

	return {
		...paths,
		exists: true,
		planSha256,
		attestationPath,
		closed,
		totalPhases: total,
		completePhases: complete,
		invalidPhaseStructure: invalidStructure,
		uncheckedCompleteLine,
		inProgressPhases: inProgress,
		pendingPhases: pending,
		firstLines50: lines.slice(0, 50).join("\n"),
		headLines30: lines.slice(0, 30).join("\n"),
		progressTail20,
	};
}

export function isAllPhasesComplete(status: PlanStatus): boolean {
	return status.exists && !status.invalidPhaseStructure && status.totalPhases > 0 && status.completePhases >= status.totalPhases;
}

export function isPlanIncomplete(status: PlanStatus): boolean {
	return status.exists && status.totalPhases > 0 && status.completePhases < status.totalPhases;
}

export function isSessionAttached(cwd: string, sessionId: string | undefined): boolean {
	try {
		const planning = entryInfo(join(cwd, ".planning"));
		if (planning && !planning.isDirectory()) return false;
		const state = sessionIsolationState(cwd);
		if (state === "absent") return true;
		if (state !== "armed" || !sessionId || !SLUG_RE.test(sessionId)) return false;
		const attachment = entryInfo(join(cwd, ".planning", "sessions", sessionId + ".attached"));
		return !!attachment?.isFile() && attachment.nlink === 1;
	} catch {
		return false;
	}
}
