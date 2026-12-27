import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, delimiter, isAbsolute, join } from "node:path";
import { afterEach, expect, it, vi } from "vitest";
import register from "../index.ts";

// Keep real plan selection and the packaged entry point. Never run a project
// interpreter if the startup regression returns.
const { child, processAPI } = vi.hoisted(() => {
	const child = vi.fn((..._args: unknown[]): unknown => { throw new Error("unexpected process launch"); });
	const api = { spawn: child, spawnSync: child, exec: child, execSync: child,
		execFile: child, execFileSync: child, fork: child };
	return { child, processAPI: { ...api, default: api } };
});
vi.mock("node:child_process", () => processAPI);
vi.mock("child_process", () => processAPI);
vi.mock("@earendil-works/pi-coding-agent", () => ({ isToolCallEventType: () => false }));

afterEach(() => {
	vi.unstubAllGlobals();
	vi.unstubAllEnvs();
	child.mockReset();
});

for (const selection of ["absent", "valid", "ambiguous"]) {
	it.each(["startup", "new", "resume", "fork", "reload"])(
		"session_start %s launches no process with " + selection + " selection",
		async (reason) => {
			vi.stubEnv("PLAN_ID", undefined);
			vi.stubEnv("PWF_PLAN_ROOT", undefined);
			const cwd = mkdtempSync(join(tmpdir(), "pwf-pi-start-"));
			try {
				// Stop the anchor walk even if the caller's temp directory lives inside a project.
				mkdirSync(join(cwd, ".git"));
				const plans = selection === "absent" ? [] : selection === "valid" ? ["demo"] : ["demo", "other"];
				for (const plan of plans) {
					const folder = join(cwd, ".planning", plan);
					mkdirSync(folder, { recursive: true });
					writeFileSync(join(folder, "task_plan.md"), "### Phase 1: Work\n**Status:** in_progress\n");
				}
				const on = vi.fn();
				register({ on, registerCommand: vi.fn() } as unknown as ExtensionAPI);
				const start = on.mock.calls.find(([event]) => event === "session_start")?.[1];
				expect(start).toBeTypeOf("function");
				const ui = { setStatus: vi.fn() };
				await start({ reason }, { cwd, ui, sessionManager: { getSessionId: () => "demo" } });
				expect(child).not.toHaveBeenCalled();
				if (selection === "valid") {
					expect(ui.setStatus).toHaveBeenCalledWith(
						"planning-with-files", "0/1 phases complete — run /plan-execute to activate hooks",
					);
				} else if (selection === "ambiguous") {
					expect(ui.setStatus).toHaveBeenCalledWith(
						"planning-with-files", expect.stringContaining("Multiple plans are available. Set PLAN_ID"),
					);
				} else {
					expect(ui.setStatus).not.toHaveBeenCalled();
				}
			} finally {
				rmSync(cwd, { recursive: true, force: true });
			}
		},
	);
}

const unsafeOutput = "PRIVATE-CANARY\u001b[0m\n".repeat(100);
const unavailable = { pid: 0, status: null, error: { code: "ENOENT" } };
const success = { pid: 123, status: 0, stdout: unsafeOutput };

async function attestOnWindows(flag: string, scoped = false) {
	vi.stubEnv("PLAN_ID", undefined);
	vi.stubEnv("PWF_PLAN_ROOT", undefined);
	// Exercise Windows candidate ordering on all CI platforms.
	vi.stubGlobal("process", Object.create(process, { platform: { value: "win32" } }));
	const workspace = mkdtempSync(join(tmpdir(), "pwf-pi-attest-"));
	const cwd = join(workspace, "project");
	const tools = join(workspace, "host tools");
	try {
		const plan = scoped ? join(cwd, ".planning", "demo") : cwd;
		mkdirSync(plan, { recursive: true });
		mkdirSync(tools);
		writeFileSync(join(plan, "task_plan.md"), "### Phase 1: Work\n**Status:** in_progress\n");
		// Inert paths only. The child API mock intercepts every launch.
		for (const name of ["powershell.exe", "pwsh.exe", "sh.exe", "python.exe"]) {
			writeFileSync(join(cwd, name), "");
			writeFileSync(join(tools, name), "");
		}
		vi.stubEnv("SystemRoot", undefined);
		vi.stubEnv("PATH", ["", ".", "bin", cwd, plan, tools].join(delimiter));
		vi.stubEnv("PWF_TRUSTED_PYTHON", join(tools, "python.exe"));
		vi.stubEnv("PYTHON_BIN", join(cwd, "python.exe"));
		const registerCommand = vi.fn();
		register({ on: vi.fn(), registerCommand } as unknown as ExtensionAPI);
		const command = registerCommand.mock.calls.find(([name]) => name === "plan-attest")?.[1];
		const ui = { notify: vi.fn() };
		await command.handler(flag, { cwd, ui, sessionManager: { getSessionId: () => "demo" } });
		expect(ui.notify).toHaveBeenCalledTimes(1);
		const [message, level] = ui.notify.mock.calls[0];
		expect(message.length).toBeLessThan(256);
		expect(message).not.toContain("PRIVATE-CANARY");
		return { level, message, cwd, tools };
	} finally {
		rmSync(workspace, { recursive: true, force: true });
	}
}

function launchedNames() {
	return child.mock.calls.map(([cmd]) => basename(String(cmd)));
}

it.each([true, false])("passes only usable host paths and the selected pins (named=%s)", async (named) => {
	const privateKeys = ["NPM_TOKEN", "OPENAI_API_KEY", "SSH_AUTH_SOCK", "BASH_ENV", "ENV",
		"PYTHONPATH", "NODE_OPTIONS", "PSModulePath", "LD_PRELOAD", "PWF_GUARD_SCOPE", "UNRELATED_KEY"];
	for (const key of privateKeys) vi.stubEnv(key, "PRIVATE-CANARY");
	child.mockReturnValueOnce(success);
	const { cwd, tools } = await attestOnWindows("", named);
	expect(child).toHaveBeenCalledTimes(1);
	const [cmd, , opts] = child.mock.calls[0];
	const { env } = opts as { env: NodeJS.ProcessEnv };
	expect(Object.keys(env).filter(key => privateKeys.includes(key))).toEqual([]);
	expect(env.PATH?.split(delimiter)).toEqual([tools]);
	expect(env.PWF_TRUSTED_PYTHON).toBe(join(tools, "python.exe"));
	expect(env.PYTHON_BIN).toBeUndefined();
	expect(env.PLAN_ID).toBe(named ? "demo" : "");
	expect(env.PWF_PLAN_ROOT).toBe(named ? cwd : "");
	expect(cmd).toBe(join(tools, "powershell.exe"));
});

for (const flag of ["", "--clear"]) {
	it.each([
		["refusal", { pid: 123, status: 1, stderr: unsafeOutput }],
		["timeout", { pid: 123, status: null, error: { code: "ETIMEDOUT", message: unsafeOutput } }],
		["access denied", { pid: 0, status: null, error: { code: "EACCES", message: unsafeOutput } }],
		["signal", { pid: 123, status: null, signal: "SIGTERM" }],
		["error after launch", { pid: 123, status: null, error: { code: "ENOENT" } }],
	])("/plan-attest " + flag + " stops after %s", async (_reason, failure) => {
		child.mockReturnValueOnce(failure).mockReturnValueOnce({ pid: 124, status: 0, stdout: "" });
		const response = await attestOnWindows(flag);
		expect(child).toHaveBeenCalledTimes(1);
		expect(launchedNames()).toEqual(["powershell.exe"]);
		expect(response.level).toBe("error");
		expect(response.message).toContain("powershell.exe");
	});

	it("/plan-attest " + flag + " can use pwsh only when powershell.exe is absent", async () => {
		child.mockReturnValueOnce(unavailable).mockReturnValueOnce(success);
		expect((await attestOnWindows(flag)).level).toBe("info");
		expect(launchedNames()).toEqual(["powershell.exe", "pwsh.exe"]);
		expect(child.mock.calls.every(([cmd]) => isAbsolute(String(cmd)))).toBe(true);
		expect(child.mock.calls[1][1]).toContain(flag ? "-Clear" : "-Target");
	});
}

it("preserves sh as the final fallback when both PowerShell executables are missing", async () => {
	child.mockReturnValueOnce(unavailable).mockReturnValueOnce(unavailable).mockReturnValueOnce(success);
	expect((await attestOnWindows("")).level).toBe("info");
	expect(launchedNames()).toEqual(["powershell.exe", "pwsh.exe", "sh.exe"]);
	expect(child.mock.calls[2][1]).toContain("--target");
});

it("/plan-attest --show never starts a helper", async () => {
	expect((await attestOnWindows("--show")).level).toBe("info");
	expect(child).not.toHaveBeenCalled();
});

it("reports a launch exception without trying an alternative or echoing private data", async () => {
	child.mockImplementationOnce(() => { throw new Error(unsafeOutput); });
	expect((await attestOnWindows("")).level).toBe("error");
	expect(child).toHaveBeenCalledTimes(1);
});

it("reports when every attestation interpreter is missing", async () => {
	child.mockReturnValueOnce(unavailable).mockReturnValueOnce(unavailable).mockReturnValueOnce(unavailable);
	const response = await attestOnWindows("");
	expect(response.level).toBe("error");
	expect(response.message).toMatch(/unavailable|not found/);
	expect(launchedNames()).toEqual(["powershell.exe", "pwsh.exe", "sh.exe"]);
});
