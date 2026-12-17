import * as crypto from "node:crypto"
import * as fs from "node:fs"
import * as os from "node:os"
import * as path from "node:path"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { toolSchema } from "../src/schema.js"
import { PlanningWithFiles } from "../src/index.js"
import { BANNER, REMINDER } from "../src/core.js"
import { SELECTION_NOTICE } from "../src/session-selection.js"

type Hooks = Awaited<ReturnType<typeof PlanningWithFiles>>

const PLAN = "### Phase 1: A\n- **Status:** complete\n\n### Phase 2: B\n- **Status:** in_progress\n"

let root: string
let prompts: unknown[]
let sessions: Record<string, { directory: string; parentID?: string }>
let lookupFails: boolean
const savedEnv: Record<string, string | undefined> = {}

function sha(file: string): string {
  return crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex")
}

async function load(): Promise<Hooks> {
  const client = {
    session: {
      get: async ({ path: { id } }: { path: { id: string } }) => {
        if (lookupFails) throw new Error("offline")
        return { data: sessions[id] ? { id, ...sessions[id] } : undefined }
      },
      promptAsync: async (opts: unknown) => {
        prompts.push(opts)
        return {}
      },
    },
  }
  return PlanningWithFiles({ client, directory: root, worktree: root, project: {}, $: {} } as never)
}

function gatedRoot(): void {
  fs.writeFileSync(path.join(root, "task_plan.md"), PLAN)
  fs.writeFileSync(path.join(root, "progress.md"), "- started\n")
  fs.writeFileSync(path.join(root, ".mode"), "autonomous gate\n")
  fs.writeFileSync(path.join(root, ".plan-attestation"), `${sha(path.join(root, "task_plan.md"))}\n`)
}

function message(sessionID = "ses_main") {
  return {
    input: { sessionID },
    output: { message: { id: "msg_1", sessionID, role: "user" as const, time: { created: 1 } }, parts: [] as Array<{ type: string; text?: string; synthetic?: boolean }> },
  }
}

beforeEach(() => {
  root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "pwf-oc-plugin-")))
  prompts = []
  lookupFails = false
  sessions = { ses_main: { directory: root }, ses_child: { directory: root, parentID: "ses_main" } }
  for (const key of ["PLANNING_DISABLED", "PWF_PLAN_ROOT", "PLAN_ID", "PWF_GATE_CAP", "XDG_STATE_HOME"]) {
    savedEnv[key] = process.env[key]
    delete process.env[key]
  }
  process.env.XDG_STATE_HOME = path.join(root, ".state")
})

afterEach(() => {
  for (const [key, value] of Object.entries(savedEnv)) {
    if (value === undefined) delete process.env[key]
    else process.env[key] = value
  }
  fs.rmSync(root, { recursive: true, force: true })
})

describe("chat.message", () => {
  it("appends the framed plan as a synthetic part, once per message", async () => {
    fs.writeFileSync(path.join(root, "task_plan.md"), "# Plan\n")
    const hooks = await load()
    const { input, output } = message()
    await hooks["chat.message"]!(input as never, output as never)
    expect(output.parts).toHaveLength(1)
    expect(output.parts[0].type).toBe("text")
    expect(output.parts[0].synthetic).toBe(true)
    expect(output.parts[0].text!.startsWith(BANNER)).toBe(true)
  })

  it("refuses two named plans without PLAN_ID with the multiple-plans notice, and PLAN_ID selects (#240)", async () => {
    for (const slug of ["2026-09-02-a", "2026-09-02-b"]) {
      fs.mkdirSync(path.join(root, ".planning", slug), { recursive: true })
      fs.writeFileSync(path.join(root, ".planning", slug, "task_plan.md"), `# ${slug}\n`)
    }
    fs.writeFileSync(path.join(root, ".planning", ".active_plan"), "2026-09-02-a\n")
    const hooks = await load()
    const ambiguous = message()
    await hooks["chat.message"]!(ambiguous.input as never, ambiguous.output as never)
    expect(ambiguous.output.parts).toHaveLength(1)
    expect(ambiguous.output.parts[0].text).toBe(SELECTION_NOTICE)

    process.env.PLAN_ID = "2026-09-02-b"
    const selected = message()
    await hooks["chat.message"]!(selected.input as never, selected.output as never)
    expect(selected.output.parts[0].text).toContain("# 2026-09-02-b")
    delete process.env.PLAN_ID
  })

  it("injects nothing without a plan, when disabled, or for a broken pin; announces ambiguity", async () => {
    const hooks = await load()
    const none = message()
    await hooks["chat.message"]!(none.input as never, none.output as never)
    expect(none.output.parts).toHaveLength(0)

    fs.writeFileSync(path.join(root, "task_plan.md"), "# Plan\n")
    process.env.PLANNING_DISABLED = "1"
    const disabled = message()
    await hooks["chat.message"]!(disabled.input as never, disabled.output as never)
    expect(disabled.output.parts).toHaveLength(0)
    delete process.env.PLANNING_DISABLED

    process.env.PWF_PLAN_ROOT = path.join(root, "missing")
    const broken = message()
    await hooks["chat.message"]!(broken.input as never, broken.output as never)
    expect(broken.output.parts).toHaveLength(0)
    delete process.env.PWF_PLAN_ROOT

    fs.mkdirSync(path.join(root, "svc", ".planning", "2026-09-02-child"), { recursive: true })
    fs.writeFileSync(path.join(root, "svc", ".planning", "2026-09-02-child", "task_plan.md"), "# CHILD\n")
    const ambiguous = message()
    await hooks["chat.message"]!(ambiguous.input as never, ambiguous.output as never)
    expect(ambiguous.output.parts[0].text).toContain("Ambiguous plan")
    expect(ambiguous.output.parts[0].text).not.toContain("# Plan")

    process.env.PWF_PLAN_ROOT = root
    const pinned = message()
    await hooks["chat.message"]!(pinned.input as never, pinned.output as never)
    expect(pinned.output.parts[0].text!.startsWith(BANNER)).toBe(true)
  })

  it("resolves the plan from the session's own directory, not the server directory", async () => {
    const other = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "pwf-oc-other-")))
    try {
      fs.writeFileSync(path.join(other, "task_plan.md"), "# OTHER PROJECT\n")
      sessions.ses_other = { directory: other }
      const hooks = await load()
      const { input, output } = message("ses_other")
      await hooks["chat.message"]!(input as never, output as never)
      expect(output.parts[0].text).toContain("OTHER PROJECT")
    } finally {
      fs.rmSync(other, { recursive: true, force: true })
    }
  })
})

describe("tool.execute.after and compaction", () => {
  it("appends the reminder to write-like tool output only when a plan exists", async () => {
    const hooks = await load()
    const before = { title: "t", output: "ok", metadata: {} }
    await hooks["tool.execute.after"]!({ tool: "write", sessionID: "ses_main", callID: "c", args: {} } as never, before as never)
    expect(before.output).toBe("ok")
    fs.writeFileSync(path.join(root, "task_plan.md"), "# Plan\n")
    const write = { title: "t", output: "ok", metadata: {} }
    await hooks["tool.execute.after"]!({ tool: "write", sessionID: "ses_main", callID: "c", args: {} } as never, write as never)
    expect(write.output).toBe(`ok\n\n${REMINDER}`)
    const read = { title: "t", output: "ok", metadata: {} }
    await hooks["tool.execute.after"]!({ tool: "read", sessionID: "ses_main", callID: "c", args: {} } as never, read as never)
    expect(read.output).toBe("ok")
  })

  it("keeps the plan pointer and attestation in the compaction context", async () => {
    gatedRoot()
    const hooks = await load()
    const output = { context: [] as string[] }
    await hooks["experimental.session.compacting"]!({ sessionID: "ses_main" } as never, output as never)
    expect(output.context).toHaveLength(1)
    expect(output.context[0]).toContain("task_plan.md in the project root")
    expect(output.context[0]).toContain(`Plan-SHA256: ${sha(path.join(root, "task_plan.md"))}`)
  })
})

describe("session.idle gate", () => {
  it("re-prompts a gated session with the gate reason, then stalls, and never touches child sessions or legacy plans", async () => {
    gatedRoot()
    const hooks = await load()
    const idle = (sessionID: string) => hooks.event!({ event: { type: "session.idle", properties: { sessionID } } } as never)
    await idle("ses_main")
    expect(prompts).toHaveLength(1)
    const body = (prompts[0] as { body: { parts: Array<{ text: string }> }; path: { id: string } })
    expect(body.path.id).toBe("ses_main")
    expect(body.body.parts[0].text).toContain("phase 'Phase 2: B' is in_progress (1/2 complete, gate block 1/20)")
    // a second idle while the re-prompt is in flight is ignored; after the next
    // message the stall rule (no plan progress) releases the stop
    await idle("ses_main")
    expect(prompts).toHaveLength(1)
    const { input, output } = message()
    await hooks["chat.message"]!(input as never, output as never)
    await idle("ses_main")
    expect(prompts).toHaveLength(1)
    await idle("ses_child")
    expect(prompts).toHaveLength(1)
    fs.unlinkSync(path.join(root, ".mode"))
    await idle("ses_main")
    expect(prompts).toHaveLength(1)
  })
})

describe("review fixes", () => {
  it("withholds the server plan on failed session lookup, retries and never gates an unknown session", async () => {
    const other = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "pwf-oc-other-")))
    try {
      fs.writeFileSync(path.join(other, "task_plan.md"), "# OTHER PROJECT\n")
      fs.writeFileSync(path.join(other, ".mode"), "autonomous gate\n")
      fs.writeFileSync(path.join(other, ".plan-attestation"), `${sha(path.join(other, "task_plan.md"))}\n`)
      fs.writeFileSync(path.join(root, "task_plan.md"), "# SERVER ROOT PLAN\n")
      sessions.ses_other = { directory: other }
      const hooks = await load()
      lookupFails = true
      const first = message("ses_other")
      await hooks["chat.message"]!(first.input as never, first.output as never)
      expect(first.output.parts).toHaveLength(0)
      const compact = { context: [] as string[] }
      await hooks["experimental.session.compacting"]({ sessionID: "ses_other" }, compact)
      expect(compact.context).toEqual([])
      await hooks.event!({ event: { type: "session.idle", properties: { sessionID: "ses_other" } } } as never)
      expect(prompts).toHaveLength(0)
      lookupFails = false
      const second = message("ses_other")
      await hooks["chat.message"]!(second.input as never, second.output as never)
      expect(second.output.parts[0]?.text).toContain("OTHER PROJECT")
    } finally {
      fs.rmSync(other, { recursive: true, force: true })
    }
  })

  it("injects at most once per message", async () => {
    fs.writeFileSync(path.join(root, "task_plan.md"), "# Plan\n")
    const hooks = await load()
    const { input, output } = message()
    await hooks["chat.message"]!(input as never, output as never)
    await hooks["chat.message"]!(input as never, output as never)
    expect(output.parts).toHaveLength(1)
  })

  it("tools follow the pin and refuse when planning is disabled or the pin is broken", async () => {
    const pinned = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "pwf-oc-pin-")))
    try {
      const hooks = await load()
      const context = { sessionID: "ses_main", messageID: "m", agent: "build", directory: root, worktree: root, abort: new AbortController().signal, metadata() {}, async ask() {} }
      process.env.PWF_PLAN_ROOT = pinned
      const init = JSON.parse(String(await hooks.tool!.pwf_init.execute({} as never, context as never)))
      expect(init.ok).toBe(true)
      expect(fs.existsSync(path.join(pinned, "task_plan.md"))).toBe(true)
      expect(fs.existsSync(path.join(root, "task_plan.md"))).toBe(false)
      const status = JSON.parse(String(await hooks.tool!.pwf_status.execute({} as never, context as never)))
      expect(status.project_dir).toBe(pinned)
      process.env.PWF_PLAN_ROOT = path.join(root, "missing")
      const broken = JSON.parse(String(await hooks.tool!.pwf_status.execute({} as never, context as never)))
      expect(broken.ok).toBe(false)
      delete process.env.PWF_PLAN_ROOT
      process.env.PLANNING_DISABLED = "1"
      const disabled = JSON.parse(String(await hooks.tool!.pwf_check.execute({} as never, context as never)))
      expect(disabled.ok).toBe(false)
    } finally {
      fs.rmSync(pinned, { recursive: true, force: true })
    }
  })
})

describe("tools", () => {
  it("exposes optional init arguments with their model-facing descriptions", async () => {
    const hooks = await load()
    const schema = await toolSchema()
    const input = schema.object(hooks.tool.pwf_init.args)
    expect(input.parse({})).toEqual({})
    expect(input.safeParse({ name: 7 }).success).toBe(false)
    expect(schema.toJSONSchema(input).properties).toMatchObject({
      name: { type: "string", description: expect.stringContaining("plan name") },
      mode: { type: "string", description: expect.stringContaining("gated") },
      template: { type: "string", description: expect.stringContaining("analytics") },
    })
  })

  it("pwf_init, pwf_status and pwf_check operate on the tool context directory", async () => {
    const hooks = await load()
    const context = { sessionID: "ses_main", messageID: "m", agent: "build", directory: root, worktree: root, abort: new AbortController().signal, metadata() {}, async ask() {} }
    const init = JSON.parse(String(await hooks.tool!.pwf_init.execute({ name: "Night run", mode: "gated" } as never, context as never)))
    expect(init.ok).toBe(true)
    expect(init.plan_id).toMatch(/-night-run$/)
    expect(init.attestation).toMatch(/^[0-9a-f]{64}$/)
    const status = JSON.parse(String(await hooks.tool!.pwf_status.execute({} as never, context as never)))
    expect(status.plan_id).toBe(init.plan_id)
    expect(status.mode).toBe("autonomous gate")
    const check = JSON.parse(String(await hooks.tool!.pwf_check.execute({} as never, context as never)))
    expect(check.complete).toBe(false)
    expect(check.message).toContain("Plan incomplete")
  })
})

describe("session-scoped plan selection", () => {
  const first = "plan-a"
  const second = "plan-b"
  const context = (sessionID: string) => ({ sessionID, directory: root })

  beforeEach(() => {
    for (const slug of [first, second]) {
      const dir = path.join(root, ".planning", slug)
      fs.mkdirSync(dir, { recursive: true })
      fs.writeFileSync(path.join(dir, "task_plan.md"), `# ${slug}\n${PLAN}`)
      fs.writeFileSync(path.join(dir, ".mode"), "autonomous gate\n")
      fs.writeFileSync(path.join(dir, ".attestation"), sha(path.join(dir, "task_plan.md")))
    }
    fs.writeFileSync(path.join(root, ".planning", ".active_plan"), first)
    sessions.ses_other = { directory: root }
  })

  async function frame(hooks: Hooks, sessionID: string) {
    const { input, output } = message(sessionID)
    await hooks["chat.message"](input, output)
    return output.parts[0]?.text
  }

  it("identifies the session choice, shell conflict and effective fallback after clearing", async () => {
    process.env.PLAN_ID = first
    const hooks = await load()
    const ctx = context("ses_main")
    const chosen = JSON.parse(await hooks.tool.pwf_select.execute({ plan_id: second }, ctx))
    expect(chosen.binding).toMatchObject({ selector: second, source: "pwf_select", guidance: expect.stringContaining("PLAN_ID differs") })
    const reloaded = await load()
    for (const tool of [reloaded.tool.pwf_status, reloaded.tool.pwf_check]) {
      const result = JSON.parse(await tool.execute({}, ctx))
      expect(result.binding).toEqual(chosen.binding)
      expect(result.plan_id).toBe(second)
    }
    const compact = { context: [] as string[] }
    await reloaded["experimental.session.compacting"](ctx, compact)
    for (const text of [await frame(reloaded, ctx.sessionID), compact.context[0]]) {
      expect(text).toContain(chosen.binding.guidance)
      expect(text).toContain("pwf_status.plan_dir")
      expect(text).toContain("PLAN_ID=plan-b")
      expect(text).not.toContain(first)
    }
    const fresh = await frame(reloaded, "ses_other")
    expect(fresh).toContain("PLAN_ID=plan-a")
    expect(fresh).not.toContain(second)
    const cleared = JSON.parse(await reloaded.tool.pwf_select.execute({ plan_id: "" }, ctx))
    expect(cleared).toMatchObject({ selected: null, binding: { selector: first, source: "PLAN_ID" } })
    expect(await frame(reloaded, ctx.sessionID)).toBe(fresh)
    expect(process.env.PLAN_ID).toBe(first)
  })

  it("keeps explicit project root distinct from the named plan root without a shell pin", async () => {
    fs.writeFileSync(path.join(root, "task_plan.md"), "# ROOT PLAN\n")
    const hooks = await load()
    const ctx = context("ses_main")
    const chosen = JSON.parse(await hooks.tool.pwf_select.execute({ plan_id: "." }, ctx))
    expect(chosen.binding).toMatchObject({ selector: ".", source: "pwf_select" })
    expect(chosen.binding.guidance).toContain("explicit path")
    expect(chosen.binding.guidance).not.toContain("PLAN_ID=.")
    expect(await frame(hooks, ctx.sessionID)).toContain(chosen.binding.guidance)
    const init = JSON.parse(await hooks.tool.pwf_init.execute({ name: "new work" }, ctx))
    expect(init.selector).toBe(init.plan_id)
    expect(init.message).toContain("pwf_select")
    expect(JSON.parse(await hooks.tool.pwf_status.execute({}, ctx)).binding.selector).toBe(".")
    const cleared = JSON.parse(await hooks.tool.pwf_select.execute({ plan_id: "" }, ctx))
    expect(cleared).toMatchObject({ binding: null, message: SELECTION_NOTICE })
  })

  it("does not suggest creating a plan on an invalid pin, or echo it during compaction", async () => {
    const hooks = await load()
    const ctx = context("ses_main")
    process.env.PLAN_ID = "missing\nforged"
    const prompt = await frame(hooks, ctx.sessionID)
    const compact = { context: [] as string[] }
    await hooks["experimental.session.compacting"](ctx, compact)
    const status = JSON.parse(await hooks.tool.pwf_status.execute({}, ctx))
    const check = JSON.parse(await hooks.tool.pwf_check.execute({}, ctx))
    for (const alert of [prompt, compact.context[0], status.message, check.message]) {
      expect(alert).toContain("PLAN_ID")
      expect(alert).not.toMatch(/forged|pwf_init|# plan-/)
    }
    const selected = JSON.parse(await hooks.tool.pwf_select.execute({ plan_id: first }, ctx))
    expect(selected.binding.guidance).not.toContain("forged")
    expect(await frame(hooks, ctx.sessionID)).toContain("# plan-a")
  })

  it("preserves nested project ambiguity on status, check and compaction", async () => {
    fs.rmSync(path.join(root, ".planning", second), { recursive: true })
    const nested = path.join(root, "service", ".planning", second)
    fs.mkdirSync(nested, { recursive: true })
    fs.writeFileSync(path.join(nested, "task_plan.md"), "# CHILD\n")
    const hooks = await load()
    const ctx = context("ses_main")
    const status = JSON.parse(await hooks.tool.pwf_status.execute({}, ctx))
    const check = JSON.parse(await hooks.tool.pwf_check.execute({}, ctx))
    const compact = { context: [] as string[] }
    await hooks["experimental.session.compacting"](ctx, compact)
    expect(status.exists).toBe(false)
    expect(status.message).toContain("Ambiguous plan")
    expect(check.message).toBe(status.message)
    expect(compact.context[0]).toContain("Ambiguous plan")
    expect(compact.context[0]).not.toContain(first)
  })

  it("replaces only its own context when a host replays a message after switching or clearing", async () => {
    const hooks = await load()
    const ctx = context("ses_main")
    const { input, output } = message(ctx.sessionID)
    const original = { type: "text", text: "[planning-with-files] user question" }
    output.parts.push(original)
    for (const selector of [first, second, ""]) {
      await hooks.tool.pwf_select.execute({ plan_id: selector }, ctx)
      await hooks["chat.message"](input, output)
      expect(output.parts).toHaveLength(2)
      expect(output.parts[0]).toBe(original)
      expect(output.parts[1].text).toContain(selector ? "# " + selector : SELECTION_NOTICE)
    }
    process.env.PLANNING_DISABLED = "1"
    await hooks["chat.message"](input, output)
    expect(output.parts).toEqual([original])
  })

  it("withholds shell guidance and completion when the selected plan fails attestation", async () => {
    const hooks = await load()
    const ctx = context("ses_main")
    process.env.PLAN_ID = first
    await hooks.tool.pwf_select.execute({ plan_id: second }, ctx)
    fs.writeFileSync(path.join(root, ".planning", second, "task_plan.md"), PLAN.replace("in_progress", "complete"))
    const compact = { context: [] as string[] }
    await hooks["experimental.session.compacting"](ctx, compact)
    const check = JSON.parse(await hooks.tool.pwf_check.execute({}, ctx))
    expect(check.complete).toBe(false)
    for (const alert of [await frame(hooks, ctx.sessionID), compact.context[0], check.message]) {
      expect(alert).toContain("TAMPERED")
      expect(alert).not.toContain("PLAN_ID=")
      expect(alert).not.toContain("Flush")
    }
  })

  it("lists, selects, switches and resumes independently of peers, the pointer and PLAN_ID", async () => {
    let hooks = await load()
    const select = (sessionID: string, plan_id?: string) =>
      hooks.tool.pwf_select.execute({ plan_id }, context(sessionID)).then(JSON.parse)
    expect(await select("ses_main")).toEqual({ ok: true, plans: [first, second] })
    const childPlan = path.join(root, "subproject", ".planning", first)
    fs.mkdirSync(childPlan, { recursive: true })
    fs.writeFileSync(path.join(childPlan, "task_plan.md"), "# CHILD")
    expect(JSON.parse(await hooks.tool.pwf_status.execute({}, context("ses_main")))).toMatchObject({
      exists: false, message: SELECTION_NOTICE, conflicts: ["subproject"],
    })
    process.env.PLAN_ID = first
    await Promise.all([select("ses_main", second), select("ses_other", first)])
    hooks = await load()
    expect(await frame(hooks, "ses_main")).toContain("# plan-b")
    expect(await frame(hooks, "ses_other")).toContain("# plan-a")
    expect(JSON.parse(await hooks.tool.pwf_status.execute({}, context("ses_main"))).plan_id).toBe(second)
    expect(JSON.parse(await hooks.tool.pwf_check.execute({}, context("ses_main"))).plan_id).toBe(second)
    expect(await select("ses_main", "../bad")).toMatchObject({ ok: false })
    expect(await frame(hooks, "ses_main")).toContain("# plan-b")
    expect(await select("ses_other", second)).toMatchObject({ ok: true, selected: second, binding: { selector: second } })
    expect(await select("ses_main", first)).toMatchObject({ ok: true, selected: first, binding: { selector: first } })
    expect(await frame(hooks, "ses_main")).toContain("# plan-a")
    expect(await frame(hooks, "ses_other")).toContain("# plan-b")
    expect(fs.readFileSync(path.join(root, ".planning", ".active_plan"), "utf8")).toBe(first)
    expect(process.env.PLAN_ID).toBe(first)
    delete process.env.PLAN_ID
    expect(await select("ses_main", "")).toMatchObject({ ok: true, selected: null, binding: null })
    expect(await frame(hooks, "ses_main")).toBe(SELECTION_NOTICE)
    expect(await frame(hooks, "ses_other")).toContain("# plan-b")
  })

  it("uses the bound plan for attestation, compaction, write reminders and completion gates", async () => {
    const hooks = await load()
    const sessionID = "ses_main"
    const dir = path.join(root, ".planning", second)
    await hooks.tool.pwf_select.execute({ plan_id: second }, context(sessionID))
    const compact = { context: [] as string[] }
    await hooks["experimental.session.compacting"]({ sessionID }, compact)
    expect(compact.context[0]).toContain(second)
    expect(compact.context[0]).toContain(sha(path.join(dir, "task_plan.md")))
    const idle = () => hooks.event({ event: { type: "session.idle", properties: { sessionID } } })
    await idle()
    expect(prompts).toHaveLength(1)
    expect(fs.existsSync(path.join(dir, ".gate_last_complete"))).toBe(true)
    expect(fs.existsSync(path.join(root, ".planning", first, ".gate_last_complete"))).toBe(false)
    const output = { output: "ok" }
    await hooks["tool.execute.after"]({ sessionID, tool: "edit" }, output)
    expect(output.output).toContain(REMINDER)
    fs.appendFileSync(path.join(dir, "task_plan.md"), "# changed\n")
    expect(await frame(hooks, sessionID)).toContain("TAMPERED")
    fs.renameSync(dir, path.join(root, "archived"))
    process.env.PLAN_ID = first
    expect(await frame(hooks, sessionID)).toContain("selection is unavailable")
    const stale = JSON.parse(await hooks.tool.pwf_status.execute({}, context(sessionID)))
    expect(stale.exists).toBe(false)
    const write = { output: "ok" }
    await hooks["tool.execute.after"]({ sessionID, tool: "edit" }, write)
    expect(write.output).toBe("ok")
    await idle()
    expect(prompts).toHaveLength(1)
  })

  it("can select the project root and refuses a binding after a host moves the session", async () => {
    fs.writeFileSync(path.join(root, "task_plan.md"), "# ROOT PLAN\n")
    let hooks = await load()
    expect(JSON.parse(await hooks.tool.pwf_select.execute({}, context("ses_main"))).plans).toEqual([".", first, second])
    await hooks.tool.pwf_select.execute({ plan_id: "." }, context("ses_main"))
    expect(await frame(hooks, "ses_main")).toContain("# ROOT PLAN")
    const namedRoot = path.join(root, ".planning", "root")
    fs.mkdirSync(namedRoot)
    fs.writeFileSync(path.join(namedRoot, "task_plan.md"), "# NAMED PLAN\n")
    await hooks.tool.pwf_select.execute({ plan_id: "root" }, context("ses_main"))
    const namedFrame = await frame(hooks, "ses_main")
    expect(namedFrame).toContain("[planning-with-files] plan: root")
    expect(namedFrame).toContain("# NAMED PLAN")
    const compact = { context: [] as string[] }
    await hooks["experimental.session.compacting"]({ sessionID: "ses_main" }, compact)
    expect(compact.context[0]).toContain(".planning/root/task_plan.md")
    const moved = path.join(root, "moved")
    fs.mkdirSync(moved)
    fs.writeFileSync(path.join(moved, "task_plan.md"), "# OTHER PROJECT\n")
    sessions.ses_main.directory = moved
    hooks = await load()
    expect(await frame(hooks, "ses_main")).toContain("selection is unavailable")
    const missingIdentity = await hooks.tool.pwf_select.execute({ plan_id: "." }, { directory: root })
    expect(JSON.parse(missingIdentity)).toMatchObject({ ok: false })
  })

  it("keeps a damaged binding closed until an explicit selection repairs it", async () => {
    const hooks = await load()
    const sessionID = "ses_main"
    await hooks.tool.pwf_select.execute({ plan_id: second }, context(sessionID))
    const directory = path.join(process.env.XDG_STATE_HOME!, "opencode", "planning-with-files", "sessions")
    const record = path.join(directory, fs.readdirSync(directory)[0])
    process.env.PLAN_ID = first
    for (const data of ["{", JSON.stringify({ version: 1, root, plan: "" }), JSON.stringify({ version: 1, root, plan: "../bad" })]) {
      fs.writeFileSync(record, data)
      expect(await frame(hooks, sessionID)).toContain("selection is unavailable")
      expect(JSON.parse(await hooks.tool.pwf_check.execute({}, context(sessionID))).complete).toBe(false)
    }
    await hooks.tool.pwf_select.execute({ plan_id: second }, context(sessionID))
    expect(await frame(hooks, sessionID)).toContain("# plan-b")
  })
})
