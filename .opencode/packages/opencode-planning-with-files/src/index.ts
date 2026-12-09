/**
 * OpenCode plugin entry for planning-with-files.
 *
 * The default definition exposes server() for OpenCode 1.x and setup() for
 * OpenCode 2.x. The named factory remains available for existing local entries.
 * Hooks (all fail open: a planning error never breaks a turn):
 *
 * - chat.message: append the framed active plan to the outgoing user message
 *   (or a once-per-turn ambiguity notice), plus the queued write reminder
 * - tool.execute.after: append the progress reminder to write-like tool output
 * - experimental.session.compacting: keep the plan pointer and attestation in
 *   the compaction summary
 * - event session.idle: the completion gate in gated mode, re-prompting the
 *   session with the gate reason (Tier 2: follow-up inject)
 * - tools pwf_init, pwf_select, pwf_status, pwf_check for the model
 */
import { initArguments, selectArguments } from "./schema.js"
import { loadSelection, resolveSelection, saveSelection, selectablePlanIds, SELECTION_NOTICE } from "./session-selection.js"
import { setupV2 } from "./v2.js"
import * as crypto from "node:crypto"
import {
  ambiguityNotice,
  buildContext,
  checkComplete,
  compactionNote,
  effectiveProjectRoot,
  evaluateGate,
  initPlan,
  planRootIsPinned,
  resolvePlan,
  summarizeStatus,
  REMINDER,
  VERSION,
  WRITE_LIKE_TOOLS,
} from "./core.js"

type Located = { root: string | null; planDir: string | null; conflicts: string[]; multiple?: true; notice?: string }

interface LegacyContext {
  directory: string
  client: {
    session: {
      get(input: { path: { id: string } }): Promise<unknown>
      promptAsync(input: { path: { id: string }; body: { parts: { type: "text"; text: string }[] } }): Promise<unknown>
    }
  }
}

type SessionInput = { sessionID: string }
type MessageOutput = { message: { id: string }; parts: { type: string; text?: unknown }[] }
type ToolContext = { directory: string; sessionID?: string }

export async function PlanningWithFiles({ client, directory }: LegacyContext, options?: Record<string, unknown>) {
  const env = process.env
  // OpenCode 2 can move an existing session to another location or subpath.
  const cacheSessionInfo = options?.cacheSessionInfo !== false
  const MAX_SESSIONS = 512
  const sessionDirs = new Map<string, string>()
  const sessionIsChild = new Map<string, boolean>()
  const gateInFlight = new Set<string>()

  type SessionInfo = { dir: string; child: boolean; known: boolean }

  function remember<T>(map: Map<string, T>, key: string, value: T): void {
    map.set(key, value)
    if (map.size > MAX_SESSIONS) {
      const oldest = map.keys().next().value
      if (oldest !== undefined) map.delete(oldest)
    }
  }

  /**
   * The session's own directory and whether it is a child (subagent) session.
   * Only a successful lookup is cached: a transient failure must not pin the
   * session to the server directory for the rest of its life. When the lookup
   * fails the caller gets the server directory for this call only and
   * `known: false`, which the gate treats as "do not re-prompt".
   */
  async function sessionInfo(sessionID: string): Promise<SessionInfo> {
    const cachedDir = cacheSessionInfo ? sessionDirs.get(sessionID) : undefined
    if (cachedDir !== undefined) return { dir: cachedDir, child: sessionIsChild.get(sessionID) ?? false, known: true }
    try {
      const result = await client.session.get({ path: { id: sessionID } })
      const session = (result as { data?: { directory?: string; parentID?: string } }).data
      if (!session) return { dir: directory, child: false, known: false }
      const dir = session.directory || directory
      const child = Boolean(session.parentID)
      if (cacheSessionInfo) {
        remember(sessionDirs, sessionID, dir)
        remember(sessionIsChild, sessionID, child)
      }
      return { dir, child, known: true }
    } catch {
      return { dir: directory, child: false, known: false }
    }
  }

  async function sessionRoot(sessionID: string): Promise<string> {
    return (await sessionInfo(sessionID)).dir
  }

  /** Tools resolve the same root as the hooks; a broken pin or the opt-out is an explicit error, never a silent fallback. */
  function toolRoot(project: string): string | { ok: false; error: string } {
    if (env.PLANNING_DISABLED === "1") return { ok: false, error: "PLANNING_DISABLED=1 is set for this session; planning-with-files is switched off." }
    const root = effectiveProjectRoot(project, env)
    if (!root) return { ok: false, error: `PWF_PLAN_ROOT=${env.PWF_PLAN_ROOT} does not resolve to an existing directory.` }
    return root
  }

  function resolveForSession(root: string, sessionID?: string, explicit = planRootIsPinned(env)) {
    try {
      const planId = loadSelection(root, sessionID)
      if (planId === undefined) {
        const resolved = resolvePlan(root, { explicit }, env)
        return { ...resolved, notice: resolved.multiple ? SELECTION_NOTICE : undefined }
      }
      const planDir = resolveSelection(root, planId)
      if (planDir) return { planDir, conflicts: [], notice: undefined }
    } catch {
      // A stale or unreadable binding cannot authorize a different plan.
    }
    return { planDir: null, conflicts: [], multiple: undefined, notice: "[planning-with-files] The saved plan selection is unavailable. Use pwf_select to choose or clear it." }
  }

  function locate(project: string, sessionID: string): Located {
    if (env.PLANNING_DISABLED === "1") return { root: null, planDir: null, conflicts: [] }
    const root = effectiveProjectRoot(project, env)
    if (!root) return { root: null, planDir: null, conflicts: [] }
    return { root, ...resolveForSession(root, sessionID) }
  }

  return {
    "chat.message": async (input: SessionInput, output: MessageOutput) => {
      try {
        gateInFlight.delete(input.sessionID)
        const located = locate(await sessionRoot(input.sessionID), input.sessionID)
        if (!located.root) return
        let text: string | null = null
        if (located.planDir) text = buildContext(located.root, located.planDir)
        else if (located.notice) text = located.notice
        else if (located.conflicts.length) text = ambiguityNotice(located.conflicts)
        if (!text) return
        const alreadyInjected = output.parts.some((part) =>
          part.type === "text" && typeof part.text === "string" && part.text.startsWith("[planning-with-files] "),
        )
        if (alreadyInjected) return
        const part = {
          id: `prt_pwf_${crypto.randomUUID().replace(/-/g, "")}`,
          sessionID: input.sessionID,
          messageID: output.message.id,
          type: "text",
          text,
          synthetic: true,
        }
        output.parts.push(part)
      } catch {
        // never break the turn
      }
    },

    "tool.execute.after": async (input: SessionInput & { tool: string }, output: { output: string }) => {
      try {
        if (!WRITE_LIKE_TOOLS.has(input.tool)) return
        const located = locate(await sessionRoot(input.sessionID), input.sessionID)
        if (!located.planDir) return
        output.output = `${output.output ?? ""}\n\n${REMINDER}`
      } catch {
        // never break the turn
      }
    },

    "experimental.session.compacting": async (input: SessionInput, output: { context: string[] }) => {
      try {
        const located = locate(await sessionRoot(input.sessionID), input.sessionID)
        if (!located.planDir || !located.root) return
        output.context.push(compactionNote(located.root, located.planDir))
      } catch {
        // never break compaction
      }
    },

    event: async ({ event }: { event: { type: string; properties?: unknown } }) => {
      if (event.type !== "session.idle") return
      const sessionID = (event.properties as { sessionID?: string } | undefined)?.sessionID
      if (!sessionID || gateInFlight.has(sessionID)) return
      try {
        const info = await sessionInfo(sessionID)
        if (!info.known || info.child) return
        const located = locate(info.dir, sessionID)
        if (!located.planDir || !located.root) return
        const reason = evaluateGate(located.root, located.planDir, env)
        if (!reason) return
        gateInFlight.add(sessionID)
        await client.session.promptAsync({
          path: { id: sessionID },
          body: { parts: [{ type: "text", text: reason }] },
        })
      } catch {
        gateInFlight.delete(sessionID)
      }
    },

    tool: {
      pwf_select: {
        description: "planning-with-files: list available plan IDs, select or switch the plan for this OpenCode session, or clear the saved selection.",
        args: await selectArguments(),
        async execute(args: { plan_id?: string }, context: ToolContext) {
          const root = toolRoot(context.directory)
          if (typeof root !== "string") return JSON.stringify(root)
          try {
            const planId = args.plan_id
            if (planId === undefined) return JSON.stringify({ ok: true, plans: selectablePlanIds(root) })
            if (!context.sessionID) return JSON.stringify({ ok: false, error: "OpenCode did not supply a session ID." })
            if (planId && !resolveSelection(root, planId)) {
              return JSON.stringify({ ok: false, error: "Unknown or unavailable plan ID. Call pwf_select without arguments to list available plans." })
            }
            saveSelection(root, context.sessionID, planId)
            gateInFlight.delete(context.sessionID)
            return JSON.stringify({ ok: true, selected: planId || null })
          } catch (error) {
            return JSON.stringify({ ok: false, error: error instanceof Error ? error.message : "Could not access session selection" })
          }
        },
      },
      pwf_init: {
        description:
          "planning-with-files: create task_plan.md, findings.md and progress.md. A name creates a .planning/YYYY-MM-DD-<slug>/ plan and updates the shared .active_plan pointer. Use pwf_select to change this session's selection. Mode autonomous or gated writes the v3 markers and attests the plan.",
        args: await initArguments(),
        async execute(args: Parameters<typeof initPlan>[1], context: ToolContext) {
          const root = toolRoot(context.directory)
          if (typeof root !== "string") return JSON.stringify(root)
          return JSON.stringify(initPlan(root, args, env))
        },
      },
      pwf_status: {
        description: "planning-with-files: summarize the active plan (id, mode, attestation, current phase, phase counts).",
        args: {},
        async execute(_args: Record<string, unknown>, context: ToolContext) {
          const root = toolRoot(context.directory)
          if (typeof root !== "string") return JSON.stringify(root)
          const resolved = resolveForSession(root, context.sessionID, true)
          const status = summarizeStatus(root, env, resolved)
          if (resolved.notice) status.message = resolved.notice
          return JSON.stringify(status)
        },
      },
      pwf_check: {
        description: "planning-with-files: report whether every phase of the active plan is complete.",
        args: {},
        async execute(_args: Record<string, unknown>, context: ToolContext) {
          const root = toolRoot(context.directory)
          if (typeof root !== "string") return JSON.stringify(root)
          const resolved = resolveForSession(root, context.sessionID, true)
          if (resolved.notice) return JSON.stringify({ plugin: VERSION, complete: false, message: resolved.notice })
          return JSON.stringify({ plugin: VERSION, ...checkComplete(root, env, resolved) })
        },
      },
    },
  }
}

export default {
  id: "opencode-planning-with-files",
  server: PlanningWithFiles,
  setup: (context: Parameters<typeof setupV2>[0]) => setupV2(context, PlanningWithFiles),
}
