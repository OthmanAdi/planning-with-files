import * as crypto from "node:crypto"
import * as fs from "node:fs"
import * as os from "node:os"
import * as path from "node:path"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import * as entry from "../src/index.js"
import { BANNER, REMINDER } from "../src/core.js"
import { SELECTION_NOTICE } from "../src/session-selection.js"

// The host is the boundary under test. Its v2 callbacks receive mutable events,
// not the v1 (input, output) pair. Fixtures follow @opencode/plugin 2.0.21.
type Callback = (event: any) => Promise<void>
type RequestMessage = {
  role: string
  content: Array<{ type: string; text?: string; [key: string]: unknown }>
}
type Definition = { id: string; server: unknown; setup(context: any): Promise<() => Promise<void>> }
const definition = (entry as unknown as { default: Definition }).default
const PLAN = "### Phase 1: A\n- **Status:** in_progress\n"
const envKeys = ["PLANNING_DISABLED", "PWF_PLAN_ROOT", "PLAN_ID", "PWF_GATE_CAP", "XDG_STATE_HOME"]
let root: string
let sessions: Record<string, { location: { directory: string }; parentID?: string; subpath?: string }>
let savedEnv: Record<string, string | undefined>
let cleanup: (() => Promise<void>) | undefined

beforeEach(() => {
  root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "pwf-v2-")))
  sessions = { main: { location: { directory: root } }, child: { location: { directory: root }, parentID: "main" } }
  savedEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]))
  for (const key of envKeys) delete process.env[key]
  process.env.XDG_STATE_HOME = path.join(root, "state")
})

afterEach(async () => {
  await cleanup?.()
  cleanup = undefined
  for (const [key, value] of Object.entries(savedEnv)) {
    if (value === undefined) delete process.env[key]
    else process.env[key] = value
  }
  fs.rmSync(root, { recursive: true, force: true })
})

function plan(base = root, gated = false) {
  fs.writeFileSync(path.join(base, "task_plan.md"), PLAN)
  fs.writeFileSync(path.join(base, "progress.md"), "- started\n")
  if (gated) {
    fs.writeFileSync(path.join(base, ".mode"), "autonomous gate\n")
    fs.writeFileSync(path.join(base, ".plan-attestation"), crypto.createHash("sha256").update(PLAN).digest("hex"))
  }
}

function request(sessionID = "main") {
  return { sessionID, system: [] as Array<{ type: string; text: string }>, messages: [] as RequestMessage[], tools: {}, options: {} }
}

async function load() {
  expect(definition, "the v2 loader requires a default definition").toBeDefined()
  const hooks: Record<string, Callback> = {}
  const tools: Record<string, any> = {}
  const prompts: any[] = []
  const disposed: string[] = []
  const queue: any[] = []
  let wake: (() => void) | undefined
  let streamClosed = false
  let failLookup = false
  const registration = (name: string) => ({ dispose: async () => { disposed.push(name) } })
  cleanup = await definition.setup({
    location: { directory: root },
    session: {
      get: async ({ sessionID }: { sessionID: string }) => {
        if (failLookup || !sessions[sessionID]) throw new Error("session unavailable")
        return sessions[sessionID]
      },
      prompt: async (input: any) => { prompts.push(input); return {} },
      hook: async (name: string, callback: Callback) => {
        hooks[name] = callback
        return registration(name)
      },
    },
    tool: {
      hook: async (name: string, callback: Callback) => {
        hooks[name] = callback
        return registration(name)
      },
      transform: async (callback: (editor: any) => void) => {
        callback({ add: (tool: any) => { tools[tool.name] = tool } })
        return registration("tools")
      },
    },
    event: {
      async *subscribe({ signal }: { signal: AbortSignal }) {
        const abort = () => wake?.()
        signal.addEventListener("abort", abort)
        try {
          while (!signal.aborted) {
            if (!queue.length) await new Promise<void>((resolve) => { wake = resolve })
            if (signal.aborted) return
            while (queue.length) {
              const item = queue.shift()
              yield item.event
              item.resolve()
            }
          }
        } finally {
          signal.removeEventListener("abort", abort)
          streamClosed = true
        }
      },
    },
  })
  return {
    hooks, tools, prompts, disposed,
    lookupFails: (value: boolean) => { failLookup = value },
    closed: () => streamClosed,
    emit: (event: any) => new Promise<void>((resolve) => { queue.push({ event, resolve }); wake?.() }),
    idle: (sessionID = "main") => new Promise<void>((resolve) => {
      queue.push({ event: { type: "session.status", data: { sessionID, status: { type: "idle" } } }, resolve })
      wake?.()
    }),
  }
}

describe("OpenCode v2", () => {
  it("exports one definition accepted by v2 and the v1 server-module loader", async () => {
    expect(definition).toMatchObject({ id: "opencode-planning-with-files", server: entry.PlanningWithFiles, setup: expect.any(Function) })
    const dogfood = await import("../../../plugins/planning-with-files.js")
    expect((dogfood as unknown as { default: unknown }).default).toBe(definition)
  })

  it("appends the current frame once, after the complete tool exchange", async () => {
    plan()
    const { hooks } = await load()
    const event = request()
    event.system.push({ type: "text", text: "host instructions" })
    event.messages.push(
      { role: "user", content: [{ type: "text", text: "hello" }] },
      { role: "assistant", content: [{ type: "tool-call", id: "c1", name: "read", input: {} }] },
      { role: "tool", content: [{ type: "tool-result", id: "c1", name: "read", result: { type: "text", value: "done" } }] },
    )
    const history = structuredClone(event.messages)
    await hooks.context(event)
    await hooks.context(event)
    expect(event.system).toEqual([{ type: "text", text: "host instructions" }])
    expect(event.messages.slice(0, -1)).toEqual(history)
    expect(event.messages.at(-1)).toEqual({ role: "user", content: [{ type: "text", text: expect.stringContaining(BANNER) }] })
    expect(event.messages.at(-1)?.content[0].text).toContain(PLAN.trim())
  })

  it("keeps the request prefix identical across edits, a blocked plan and re-attestation", async () => {
    plan(root, true)
    const { hooks } = await load()
    const event = request()
    event.system.push({ type: "text", text: "host instructions" })
    event.messages.push({ role: "user", content: [{ type: "text", text: "continue" }] })
    const prefix = JSON.stringify([event.system, event.messages])
    async function frame() {
      const current = structuredClone(event)
      await hooks.context(current)
      expect(JSON.stringify([current.system, current.messages.slice(0, -1)])).toBe(prefix)
      return current.messages.at(-1)?.content[0].text
    }
    expect(await frame()).toContain(PLAN.trim())
    const edited = PLAN + "new task detail"
    fs.writeFileSync(path.join(root, "task_plan.md"), edited)
    const blocked = await frame()
    expect(blocked).toContain("PLAN TAMPERED")
    expect(blocked).not.toContain("new task detail")
    fs.writeFileSync(path.join(root, ".plan-attestation"), crypto.createHash("sha256").update(edited).digest("hex"))
    expect(await frame()).toContain("new task detail")
    fs.appendFileSync(path.join(root, "progress.md"), "new progress detail")
    expect(await frame()).toContain("new progress detail")
  })

  it("respects session locations, subpaths and explicit project pins", async () => {
    const other = path.join(root, "other")
    const nested = path.join(other, "nested")
    fs.mkdirSync(nested, { recursive: true })
    plan(nested)
    sessions.main = { location: { directory: other }, subpath: "nested" }
    const { hooks, tools } = await load()
    const event = request()
    await hooks.context(event)
    expect(event.messages.at(-1)?.content[0].text).toContain(PLAN.trim())
    const result = JSON.parse((await tools.pwf_status.execute({}, { sessionID: "main" })).content)
    expect(result.plan_dir).toBe(nested)
    process.env.PWF_PLAN_ROOT = root
    const pinned = request()
    await hooks.context(pinned)
    expect(pinned.messages).toHaveLength(0)
  })

  it("respects opt-out, invalid pins and multiple named plans", async () => {
    plan()
    const { hooks, tools } = await load()
    process.env.PLANNING_DISABLED = "1"
    const disabled = request()
    await hooks.context(disabled)
    expect(disabled.messages).toHaveLength(0)
    expect(JSON.parse((await tools.pwf_init.execute({}, { sessionID: "main" })).content).ok).toBe(false)
    delete process.env.PLANNING_DISABLED
    process.env.PWF_PLAN_ROOT = path.join(root, "missing")
    const broken = request()
    await hooks.context(broken)
    expect(broken.messages).toHaveLength(0)
    delete process.env.PWF_PLAN_ROOT
    for (const id of ["a", "b"]) {
      const dir = path.join(root, ".planning", id)
      fs.mkdirSync(dir, { recursive: true })
      plan(dir)
    }
    const ambiguous = request()
    await hooks.context(ambiguous)
    expect(ambiguous.messages.at(-1)?.content[0].text).toBe(SELECTION_NOTICE)
  })

  it("switches the context tail for one session while preserving the other session's selection", async () => {
    for (const id of ["alpha", "beta"]) {
      const dir = path.join(root, ".planning", id)
      fs.mkdirSync(dir, { recursive: true })
      plan(dir)
      fs.appendFileSync(path.join(dir, "progress.md"), `working on ${id}`)
    }
    const { hooks, tools } = await load()
    async function select(sessionID: string, id: string) {
      const reply = await tools.pwf_select.execute({ plan_id: id }, { sessionID })
      expect(JSON.parse(reply.content).ok).toBe(true)
    }
    async function contextText(sessionID: string) {
      const event = request(sessionID)
      await hooks.context(event)
      expect(event.system).toEqual([])
      return event.messages.at(-1)?.content[0].text
    }
    await select("main", "alpha")
    await select("child", "beta")
    expect(await contextText("main")).toContain("working on alpha")
    await select("main", "beta")
    expect(await contextText("main")).toContain("working on beta")
    await select("main", "alpha")
    expect(await contextText("child")).toContain("working on beta")
  })

  it("follows a moved session instead of reusing its previous project", async () => {
    plan()
    const moved = path.join(root, "moved")
    fs.mkdirSync(moved)
    const host = await load()
    await host.hooks.context(request())
    plan(moved)
    fs.appendFileSync(path.join(moved, "task_plan.md"), "\nMOVED SESSION PLAN\n")
    sessions.main = { location: { directory: moved } }
    const event = request()
    await host.hooks.context(event)
    expect(event.messages.at(-1)?.content[0].text).toContain("MOVED SESSION PLAN")
    const status = JSON.parse((await host.tools.pwf_status.execute({}, { sessionID: "main" })).content)
    expect(status.plan_dir).toBe(moved)
  })

  it("explains a session's override in the request tail and compaction, then refuses a lost binding", async () => {
    for (const id of ["one", "two"]) {
      const dir = path.join(root, ".planning", id)
      fs.mkdirSync(dir, { recursive: true })
      plan(dir)
      fs.appendFileSync(path.join(dir, "progress.md"), "work for " + id)
    }
    process.env.PLAN_ID = "one"
    const host = await load()
    const ctx = { sessionID: "main" }
    const reply = JSON.parse((await host.tools.pwf_select.execute({ plan_id: "two" }, ctx)).content)
    expect(reply.binding).toMatchObject({ selector: "two", source: "pwf_select" })
    const event = request()
    await host.hooks.context(event)
    await host.hooks.compaction(event)
    expect(event.messages.at(-1)?.content[0].text).toContain(reply.binding.guidance)
    expect(event.system.at(-1)?.text).toContain(reply.binding.guidance)
    expect(JSON.parse((await host.tools.pwf_status.execute({}, ctx)).content).binding).toEqual(reply.binding)
    fs.renameSync(path.join(root, ".planning", "two"), path.join(root, "retired"))
    const stale = request()
    await host.hooks.compaction(stale)
    expect(stale.system[0].text).toContain("selection is unavailable")
    expect(stale.system[0].text).not.toContain("work for one")
    host.lookupFails(true)
    await host.hooks.context(event)
    expect(event.messages).toHaveLength(0)
  })

  it("preserves text, structured output and attachments when adding write reminders", async () => {
    plan()
    const { hooks } = await load()
    const text = { tool: "write", sessionID: "main", status: "completed", result: { content: "saved", output: { ok: true } } }
    await hooks["execute.after"](text)
    expect(text.result.content).toBe(`saved\n\n${REMINDER}`)
    expect(text.result.output).toEqual({ ok: true })
    const attachment = { type: "file", uri: "file:///tmp/example.png", mime: "image/png" }
    const rich = { tool: "edit", sessionID: "main", status: "completed", result: { content: [attachment], metadata: { title: "saved" } } }
    await hooks["execute.after"](rich)
    expect(rich.result.content).toEqual([attachment, { type: "text", text: REMINDER }])
    expect(rich.result.metadata).toEqual({ title: "saved" })
    const failed = { tool: "write", sessionID: "main", status: "error", error: { message: "denied" } }
    await hooks["execute.after"](failed)
    expect(failed).not.toHaveProperty("result")
    const read = { tool: "read", sessionID: "main", status: "completed", result: { content: "read" } }
    await hooks["execute.after"](read)
    expect(read.result.content).toBe("read")
  })

  it("carries the plan pointer and attestation through compaction", async () => {
    plan(root, true)
    const { hooks } = await load()
    const event = request()
    await hooks.compaction(event)
    expect(event.system[0].text).toContain("task_plan.md")
    expect(event.system[0].text).toContain(`Plan-SHA256: ${crypto.createHash("sha256").update(PLAN).digest("hex")}`)
  })

  it("registers working planning tools using the v2 result format", async () => {
    const { tools } = await load()
    expect(Object.keys(tools).sort()).toEqual(["pwf_check", "pwf_init", "pwf_select", "pwf_status"])
    const result = JSON.parse((await tools.pwf_init.execute({ name: "v2 plan" }, { sessionID: "main" })).content)
    expect(result.ok).toBe(true)
    expect(fs.existsSync(path.join(result.plan_dir, "task_plan.md"))).toBe(true)
    const status = JSON.parse((await tools.pwf_status.execute({}, { sessionID: "main" })).content)
    expect(status.plan_id).toBe(result.plan_id)
    const checked = JSON.parse((await tools.pwf_check.execute({}, { sessionID: "main" })).content)
    expect(checked.complete).toBe(false)
  })

  it("re-prompts once on v2 idle and releases the gate when progress stalls", async () => {
    plan(root, true)
    const host = await load()
    await host.idle()
    expect(host.prompts).toHaveLength(1)
    expect(host.prompts[0]).toMatchObject({ sessionID: "main", text: expect.stringContaining("[planning-with-files]") })
    await host.idle()
    expect(host.prompts).toHaveLength(1)
    await host.hooks.context(request())
    await host.idle()
    expect(fs.readFileSync(path.join(root, ".gate_last_progress"), "utf8")).toBeTruthy()
    expect(host.prompts).toHaveLength(1)
  })

  it("honours solo and worker progress on v2 idle, then stops at the cap", async () => {
    plan(root, true)
    process.env.PWF_GATE_CAP = "3"
    const host = await load()
    await host.idle()
    expect(host.prompts[0].text).toContain("gate block 1/3")

    fs.appendFileSync(path.join(root, "progress.md"), "- checked the adapter\n")
    await host.hooks.context(request())
    await host.idle()
    expect(host.prompts[1].text).toContain("gate block 2/3")

    fs.writeFileSync(path.join(root, "ledger-worker.jsonl"), "{}\n")
    await host.hooks.context(request())
    await host.idle()
    expect(host.prompts[2].text).toContain("gate block 3/3")

    fs.appendFileSync(path.join(root, "progress.md"), "- finished verification\n")
    await host.hooks.context(request())
    await host.idle()
    expect(host.prompts).toHaveLength(3)
  })

  it("never gates child or unknown sessions and retries a failed session lookup", async () => {
    plan(root, true)
    const host = await load()
    await host.idle("child")
    await host.idle("missing")
    host.lookupFails(true)
    await host.idle()
    await host.hooks.context(request())
    expect(host.prompts).toHaveLength(0)
    host.lookupFails(false)
    await host.idle()
    expect(host.prompts).toHaveLength(1)
  })

  it("stops the event stream and disposes all registrations on unload", async () => {
    const host = await load()
    await cleanup!()
    cleanup = undefined
    expect(host.closed()).toBe(true)
    expect(host.disposed.sort()).toEqual(["compaction", "context", "execute.after", "tools"])
  })

  it("disposes earlier registrations when a later registration fails", async () => {
    let disposed = false
    await expect(definition.setup({
      location: { directory: root },
      session: { hook: async () => ({ dispose: async () => { disposed = true } }) },
      tool: { hook: async () => { throw new Error("registration failed") } },
    })).rejects.toThrow("registration failed")
    expect(disposed).toBe(true)
  })
})
