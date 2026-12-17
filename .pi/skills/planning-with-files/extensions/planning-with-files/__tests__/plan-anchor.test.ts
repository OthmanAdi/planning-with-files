import { linkSync, mkdirSync, mkdtempSync, realpathSync, rmSync, symlinkSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { isSessionAttached, readPlanStatus, resolvePlanPaths, SESSION_PLAN_AMBIGUOUS_NOTICE } from "../plan.ts";
import { planLabel } from "../runtime.ts";

// Issue #208: the Pi session cwd follows the live shell. Before v3.8.1 an
// agent that cd'd into a subdirectory lost the project's plan entirely
// (scope=none, recitation dark, "No task_plan.md found" warning on every
// write/edit). Resolution now anchors on the nearest ancestor with planning
// state, bounded by a .git repository boundary and a depth cap.

const tempRoots: string[] = [];

function makeWorkspace(): string {
	const cwd = mkdtempSync(join(tmpdir(), "pwf-pi-anchor-"));
	tempRoots.push(cwd);
	return cwd;
}

function writeScopedPlan(root: string, id: string, content: string): void {
	const planDir = join(root, ".planning", id);
	mkdirSync(planDir, { recursive: true });
	writeFileSync(join(planDir, "task_plan.md"), content);
}

function writeRootPlan(root: string, content: string): void {
	writeFileSync(join(root, "task_plan.md"), content);
}

beforeEach(() => {
	vi.stubEnv("PLAN_ID", undefined);
	vi.stubEnv("PWF_PLAN_ROOT", undefined);
});

afterEach(() => {
	vi.unstubAllEnvs();
	while (tempRoots.length > 0) {
		const root = tempRoots.pop();
		if (root) rmSync(root, { recursive: true, force: true });
	}
});

describe("Pi project and task bindings", () => {
	it("resolves the pinned project from a parent with a different plan and refuses a pin with no plan", () => {
		const root = makeWorkspace();
		const project = join(root, "nested project");
		writeRootPlan(root, "# Wrong workspace");
		mkdirSync(project);
		vi.stubEnv("PWF_PLAN_ROOT", project);
		expect(readPlanStatus(root).exists).toBe(false);
		writeRootPlan(project, "# Pinned project");
		expect(readPlanStatus(root)).toMatchObject({
			scope: "root", cwd: realpathSync(project), firstLines50: "# Pinned project",
		});
		writeScopedPlan(project, "one", "# One");
		writeScopedPlan(project, "two", "# Two");
		expect(readPlanStatus(root).selectionError).toBe("session-plan-ambiguous");
		vi.stubEnv("PLAN_ID", "two");
		expect(readPlanStatus(root).firstLines50).toBe("# Two");
	});

	it("never falls through an invalid root or plan ID to cwd", () => {
		const root = makeWorkspace();
		writeRootPlan(root, "# Wrong workspace");
		writeScopedPlan(root, "one", "# Wrong task");
		for (const pin of [".", join(root, "missing"), join(root, "task_plan.md"), "//server/share", "C:relative"]) {
			vi.stubEnv("PWF_PLAN_ROOT", pin);
			expect(readPlanStatus(root)).toMatchObject({ exists: false, selectionError: "invalid-root" });
		}
		vi.stubEnv("PWF_PLAN_ROOT", "");
		for (const id of [" ", " one", "one ", "one\n", "two"]) {
			vi.stubEnv("PLAN_ID", id);
			expect(readPlanStatus(root)).toMatchObject({ exists: false, selectionError: "invalid-plan-id" });
		}
	});

	it("disregards the shared pointer in an unbound multi-plan project", () => {
		const root = makeWorkspace();
		writeScopedPlan(root, "one", "# One");
		writeScopedPlan(root, "two", "# Two");
		writeFileSync(join(root, ".planning", ".active_plan"), "two\n");
		expect(readPlanStatus(root)).toMatchObject({ exists: false, selectionError: "session-plan-ambiguous" });
		expect(readPlanStatus(join(root, ".planning", "one")).selectionError).toBe("session-plan-ambiguous");
		vi.stubEnv("PLAN_ID", "two");
		expect(readPlanStatus(join(root, ".planning", "one")).firstLines50).toBe("# Two");
	});

	it("allows an explicit project junction and honors isolation even when cwd is a plan directory", () => {
		const root = makeWorkspace();
		const project = join(root, "project");
		writeScopedPlan(project, "one", "# Selected");
		const alias = join(root, "alias");
		symlinkSync(project, alias, "junction");
		vi.stubEnv("PWF_PLAN_ROOT", alias);
		expect(readPlanStatus(root).firstLines50).toBe("# Selected");
		vi.stubEnv("PWF_PLAN_ROOT", "");
		mkdirSync(join(project, ".planning", "sessions"));
		const inside = join(project, ".planning", "one");
		expect(readPlanStatus(inside, { id: "detached" }).selectionError).toBe("detached");
	});

	it("rejects links and traversal in attachment sentinels", () => {
		const root = makeWorkspace();
		const sessions = join(root, ".planning", "sessions");
		mkdirSync(sessions, { recursive: true });
		const source = join(root, ".planning", "foo.attached");
		writeFileSync(source, "");
		linkSync(source, join(sessions, "alpha.attached"));
		expect(isSessionAttached(root, "alpha")).toBe(false);
		expect(isSessionAttached(root, "../foo")).toBe(false);
	});

	it("refuses a linked planning directory and in-project plan aliases", () => {
		const root = makeWorkspace();
		const project = join(root, "project");
		mkdirSync(project);
		writeScopedPlan(root, "one", "# Hidden");
		symlinkSync(join(root, ".planning"), join(project, ".planning"), "junction");
		expect(readPlanStatus(project).exists).toBe(false);
		symlinkSync(join(root, ".planning", "one"), join(root, ".planning", "alias"), "junction");
		expect(readPlanStatus(root).planId).toBe("one");
		vi.stubEnv("PLAN_ID", "alias");
		expect(readPlanStatus(root).exists).toBe(false);
	});

	it.each(["task_plan.md", "progress.md"])("blocks a hard-linked or oversized %s", (file) => {
		const root = makeWorkspace();
		const dir = join(root, ".planning", "one");
		writeScopedPlan(root, "one", "# Selected");
		const target = join(dir, file);
		const external = join(root, "outside.txt");
		writeFileSync(external, "OUTSIDE CANARY");
		if (file === "task_plan.md") rmSync(target);
		linkSync(external, target);
		vi.stubEnv("PLAN_ID", "one");
		expect(readPlanStatus(root)).toMatchObject({ exists: false, firstLines50: "", progressTail20: "" });
		rmSync(target);
		writeFileSync(target, Buffer.alloc(4 * 1024 * 1024 + 1));
		expect(readPlanStatus(root).exists).toBe(false);
	});

	for (const file of ["task_plan.md", "progress.md"]) it("does not follow a symlinked " + file, (ctx) => {
		const root = makeWorkspace();
		const target = join(root, file);
		if (file === "progress.md") writeRootPlan(root, "# Selected");
		writeFileSync(join(root, "outside.txt"), "OUTSIDE CANARY");
		try {
			symlinkSync(join(root, "outside.txt"), target, "file");
		} catch (error) {
			if ((error as NodeJS.ErrnoException).code === "EPERM") return ctx.skip();
			throw error;
		}
		expect(readPlanStatus(root)).toMatchObject({ exists: false, firstLines50: "", progressTail20: "" });
	});
});

describe("resolvePlanPaths anchor walk (#208)", () => {
	it("resolves the ancestor scoped plan from a subdirectory", () => {
		const root = makeWorkspace();
		writeScopedPlan(root, "2026-07-21-demo", "# Task Plan: demo\n### Phase 1\n- **Status:** in_progress\n");
		const sub = join(root, "src", "nested");
		mkdirSync(sub, { recursive: true });

		const paths = resolvePlanPaths(sub);
		expect(paths.scope).toBe("scoped");
		expect(paths.planId).toBe("2026-07-21-demo");

		const status = readPlanStatus(sub);
		expect(status.exists).toBe(true);
	});

	it("resolves the ancestor root plan from a subdirectory", () => {
		const root = makeWorkspace();
		writeRootPlan(root, "# Task Plan: rooty\n### Phase 1\n- **Status:** complete\n");
		const sub = join(root, "lib");
		mkdirSync(sub, { recursive: true });

		const paths = resolvePlanPaths(sub);
		expect(paths.scope).toBe("root");
		expect(paths.planPath).toBe(join(root, "task_plan.md"));
	});

	it("does not walk past a .git repository boundary", () => {
		const outer = makeWorkspace();
		writeScopedPlan(outer, "2026-07-21-outer", "# Task Plan: outer\n");
		const repo = join(outer, "inner-repo");
		mkdirSync(join(repo, ".git"), { recursive: true });
		const sub = join(repo, "src");
		mkdirSync(sub, { recursive: true });

		// From inside inner-repo (which has no plan), the outer plan must not
		// leak in: the .git boundary stops the walk.
		expect(resolvePlanPaths(sub).scope).toBe("none");
		expect(resolvePlanPaths(repo).scope).toBe("none");
	});

	it("keeps slug-beats-root precedence at the anchor (documented since v2.40.0)", () => {
		const root = makeWorkspace();
		writeRootPlan(root, "# Task Plan: FRESH ROOT\n### Phase 1\n- **Status:** complete\n");
		writeScopedPlan(root, "2026-01-01-stale-old", "# Task Plan: STALE OLD\n### Phase 1\n- **Status:** in_progress\n");

		const paths = resolvePlanPaths(root);
		expect(paths.scope).toBe("scoped");
		expect(paths.planId).toBe("2026-01-01-stale-old");
	});

	it("still reports none when no ancestor carries planning state", () => {
		const root = makeWorkspace();
		const sub = join(root, "plain", "dir");
		mkdirSync(sub, { recursive: true });
		expect(resolvePlanPaths(sub).scope).toBe("none");
		expect(readPlanStatus(sub).exists).toBe(false);
	});

	it("respects an explicit PLAN_ID pin from a subdirectory", () => {
		const root = makeWorkspace();
		writeScopedPlan(root, "2026-07-21-pinned", "# Task Plan: pinned\n");
		writeScopedPlan(root, "2026-07-21-newer", "# Task Plan: newer\n");
		const sub = join(root, "deep");
		mkdirSync(sub, { recursive: true });

		const previous = process.env.PLAN_ID;
		process.env.PLAN_ID = "2026-07-21-pinned";
		try {
			const paths = resolvePlanPaths(sub);
			expect(paths.scope).toBe("scoped");
			expect(paths.planId).toBe("2026-07-21-pinned");
		} finally {
			if (previous === undefined) delete process.env.PLAN_ID;
			else process.env.PLAN_ID = previous;
		}
	});

	it("refuses shared-pointer selection when session isolation has several live plans", () => {
		const root = makeWorkspace();
		writeScopedPlan(root, "plan-a", "# Task Plan: A\n");
		writeScopedPlan(root, "plan-b", "# Task Plan: B\n");
		writeFileSync(join(root, ".planning", ".active_plan"), "plan-a\n");
		mkdirSync(join(root, ".planning", "sessions"), { recursive: true });
		writeFileSync(join(root, ".planning", "sessions", "alpha.attached"), "");

		const paths = resolvePlanPaths(root);
		expect(paths.scope).toBe("none");
		expect(paths.selectionError).toBe("session-plan-ambiguous");
		expect(SESSION_PLAN_AMBIGUOUS_NOTICE).toContain("Set PLAN_ID=<slug>");
	});

	it("keeps an armed single-plan session and explicit PLAN_ID selection usable", () => {
		const root = makeWorkspace();
		writeScopedPlan(root, "plan-a", "# Task Plan: A\n");
		mkdirSync(join(root, ".planning", "sessions"), { recursive: true });

		expect(resolvePlanPaths(root).planId).toBe("plan-a");

		writeScopedPlan(root, "plan-b", "# Task Plan: B\n");
		const previous = process.env.PLAN_ID;
		process.env.PLAN_ID = "plan-a";
		try {
			expect(resolvePlanPaths(root).planId).toBe("plan-a");
		} finally {
			if (previous === undefined) delete process.env.PLAN_ID;
			else process.env.PLAN_ID = previous;
		}
	});

	it("fails closed when the sessions sentinel is malformed", () => {
		const root = makeWorkspace();
		mkdirSync(join(root, ".planning"), { recursive: true });
		writeFileSync(join(root, ".planning", "sessions"), "not a directory");

		expect(isSessionAttached(root, "alpha")).toBe(false);
	});
});

describe("slug validation and containment parity with the sh resolver (v3.8.1)", () => {
	it("rejects a traversal PLAN_ID instead of escaping .planning", () => {
		const root = makeWorkspace();
		mkdirSync(join(root, "project", ".planning"), { recursive: true });
		mkdirSync(join(root, "outside"), { recursive: true });
		writeFileSync(join(root, "outside", "task_plan.md"), "# escaped");

		const previous = process.env.PLAN_ID;
		process.env.PLAN_ID = "../../outside";
		try {
			const paths = resolvePlanPaths(join(root, "project"));
			expect(paths.scope).not.toBe("scoped");
			expect(paths.planPath ?? "").not.toContain("outside");
		} finally {
			if (previous === undefined) delete process.env.PLAN_ID;
			else process.env.PLAN_ID = previous;
		}
	});

	it("stops on a PLAN_ID containing whitespace instead of resolving another plan (#237)", () => {
		const root = makeWorkspace();
		writeScopedPlan(root, "plan a", "# spaced");
		writeScopedPlan(root, "plan-fallback", "# fallback");

		const previous = process.env.PLAN_ID;
		process.env.PLAN_ID = "plan a";
		try {
			const paths = resolvePlanPaths(root);
			expect(paths.scope).toBe("none");
			expect(paths.planId).toBeUndefined();
		} finally {
			if (previous === undefined) delete process.env.PLAN_ID;
			else process.env.PLAN_ID = previous;
		}
	});

	it("stops when a valid-shape PLAN_ID names no directory, ignoring .active_plan (#237)", () => {
		const root = makeWorkspace();
		writeScopedPlan(root, "plan-active", "# active");
		writeFileSync(join(root, ".planning", ".active_plan"), "plan-active");

		const previous = process.env.PLAN_ID;
		process.env.PLAN_ID = "plan-actve";
		try {
			const paths = resolvePlanPaths(root);
			expect(paths.scope).toBe("none");
			expect(paths.planId).toBeUndefined();
		} finally {
			if (previous === undefined) delete process.env.PLAN_ID;
			else process.env.PLAN_ID = previous;
		}
	});

	it("rejects a hidden .active_plan target and falls through", () => {
		const root = makeWorkspace();
		writeScopedPlan(root, ".hidden-plan", "# hidden");
		writeScopedPlan(root, "plan-a", "# visible");
		writeFileSync(join(root, ".planning", ".active_plan"), ".hidden-plan");

		const paths = resolvePlanPaths(root);
		expect(paths.planId).toBe("plan-a");
	});

	it("single-plan selection skips slug-invalid directory names", () => {
		const root = makeWorkspace();
		writeScopedPlan(root, "plan-valid", "# valid");
		const bad = join(root, ".planning", "plan invalid name");
		mkdirSync(bad, { recursive: true });
		writeFileSync(join(bad, "task_plan.md"), "# bad");
		const future = Date.now() / 1000 + 300;
		utimesSync(join(bad, "task_plan.md"), future, future);

		const paths = resolvePlanPaths(root);
		expect(paths.planId).toBe("plan-valid");
	});

	it("rejects a junctioned slug dir pointing outside the project", () => {
		const root = makeWorkspace();
		const outside = join(root, "outside-target");
		mkdirSync(outside, { recursive: true });
		writeFileSync(join(outside, "task_plan.md"), "# outside");
		const project = join(root, "project");
		mkdirSync(join(project, ".planning"), { recursive: true });
		try {
			symlinkSync(outside, join(project, ".planning", "2026-07-21-evil"), "junction");
		} catch {
			return; // junction creation not permitted on this runner; nothing to assert
		}

		const paths = resolvePlanPaths(project);
		expect(paths.scope).not.toBe("scoped");
	});

	it("sanitizes the injected plan label", () => {
		const status = {
			scope: "scoped",
			planId: "evil`slug with spaces{and}stuff",
		} as unknown as Parameters<typeof planLabel>[0];
		const label = planLabel(status);
		expect(label.startsWith("plan: ")).toBe(true);
		expect(label.slice(6)).toMatch(/^[A-Za-z0-9._-]+$/);
	});

	// Issue #210: parity mode re-sends the progress tail every turn, so a moving
	// wall-clock time costs cache reuse for everything after it. The shell hooks
	// have flattened these since v2.40; this route had not.
	it("flattens wall-clock times in the injected progress tail", () => {
		const root = mkdtempSync(join(tmpdir(), "pwf-clock-"));
		mkdirSync(join(root, ".planning", "demo"), { recursive: true });
		writeFileSync(
			join(root, ".planning", "demo", "task_plan.md"),
			"# Plan\n\n### Phase 1: a\n- **Status:** in_progress\n",
		);
		writeFileSync(
			join(root, ".planning", "demo", "progress.md"),
			"# Progress\n- landed at 2026-08-01T11:02:55Z\n- again at 2026-08-01T09:16:03.221Z\n" +
				"- offset 2026-08-01T14:30:00+02:00\n",
		);
		writeFileSync(join(root, ".planning", ".active_plan"), "demo\n");

		const status = readPlanStatus(root);
		expect(status.progressTail20).not.toContain("T11:02:55");
		expect(status.progressTail20).not.toContain("T09:16:03");
		expect(status.progressTail20).not.toContain("T14:30:00");
		expect(status.progressTail20).toContain("T00:00:00Z");
		// The UTC offset itself is content, only the clock is flattened.
		expect(status.progressTail20).toContain("T00:00:00+02:00");
		rmSync(root, { recursive: true, force: true });
	});
});
