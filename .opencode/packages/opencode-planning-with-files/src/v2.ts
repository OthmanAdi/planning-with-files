/** OpenCode 2.x registrations around the same planning hooks used by 1.x. */
import type { z } from "zod"
import { toolSchema } from "./schema.js"
import * as path from "node:path"
import type { PlanningWithFiles } from "./index.js"

type Registration = { dispose(): Promise<void> }
type TextPart = { type: "text"; text: string }
type ModelMessage = { role: string; content: readonly { type: string }[] }
type ModelEvent = { sessionID: string; system: TextPart[]; messages: ModelMessage[] }
type ToolEvent = { tool: string; sessionID: string } & (
  | { status: "completed"; result: { content?: string | readonly unknown[] } }
  | { status: "error" }
)
type ToolDefinition = {
  name: string
  description: string
  input: z.ZodObject
  options: { codemode: false }
  execute(args: Record<string, unknown>, context: { sessionID: string }): Promise<{ content: string }>
}

// OpenCode supplies these services. Describe the subset used here so installing
// the plugin does not pull in a second copy of either host's SDK.
interface Context {
  location: { directory: string }
  session: {
    get(input: { sessionID: string }, options: { signal: AbortSignal }): Promise<{ location: { directory: string }; subpath?: string; parentID?: string }>
    prompt(input: { sessionID: string; text: string }, options: { signal: AbortSignal }): Promise<unknown>
    hook(name: "context" | "compaction", callback: (event: ModelEvent) => Promise<void>): Promise<Registration>
  }
  tool: {
    hook(name: "execute.after", callback: (event: ToolEvent) => Promise<void>): Promise<Registration>
    transform(callback: (editor: { add(tool: ToolDefinition): void }) => void): Promise<Registration>
  }
  event: {
    subscribe(options: { signal: AbortSignal }): AsyncIterable<{ type: string; data: unknown }>
  }
}

export async function setupV2(context: Context, createLegacy: typeof PlanningWithFiles): Promise<() => Promise<void>> {
  const schema = await toolSchema()
  const controller = new AbortController()
  const registrations: Array<{ dispose(): Promise<void> }> = []
  const injectedFrames = new WeakSet<ModelMessage>()
  let events: Promise<void> | undefined

  async function sessionDirectory(sessionID: string) {
    const session = await context.session.get({ sessionID }, { signal: controller.signal })
    return { directory: path.resolve(session.location.directory, session.subpath ?? "."), parentID: session.parentID }
  }

  // The shared factory reads only directory and these two client methods.
  // Translate the v2 wire shapes here instead of duplicating gate/resolver logic.
  const hooks = await createLegacy({
    directory: context.location.directory,
    client: {
      session: {
        get: async ({ path: { id } }: { path: { id: string } }) => ({ data: await sessionDirectory(id) }),
        promptAsync: async ({ path: { id }, body }: { path: { id: string }; body: { parts: Array<{ text: string }> } }) =>
          context.session.prompt({ sessionID: id, text: body.parts.map((part) => part.text).join("\n\n") }, { signal: controller.signal }),
      },
    },
  }, { cacheSessionInfo: false })

  async function dispose() {
    controller.abort()
    await events
    await Promise.allSettled(registrations.splice(0).reverse().map((registration) => registration.dispose()))
  }

  try {
    registrations.push(await context.session.hook("context", async (event) => {
      // Some hosts replay a hook on the same request object. Replace only the
      // request-local frame we added, never user-authored or historical text.
      const last = event.messages.at(-1)
      if (last && injectedFrames.has(last)) event.messages.pop()
      const output = { message: { id: "pwf-context" }, parts: [] as TextPart[] }
      await hooks["chat.message"]?.({ sessionID: event.sessionID }, output)
      if (!output.parts.length) return
      // The context hook runs on tool continuations too. Appending after the
      // complete exchange leaves the system prefix and tool call/result pairs intact.
      const frame = { role: "user", content: output.parts.map(({ text }) => ({ type: "text", text })) }
      injectedFrames.add(frame)
      event.messages.push(frame)
    }))

    registrations.push(await context.tool.hook("execute.after", async (event) => {
      if (event.status !== "completed") return
      const output = { title: "", output: "", metadata: {} }
      await hooks["tool.execute.after"]?.(
        { tool: event.tool, sessionID: event.sessionID },
        output,
      )
      if (!output.output) return
      const content = event.result.content
      event.result = {
        ...event.result,
        content: typeof content === "string"
          ? content + output.output
          : [...(content ?? []), { type: "text", text: output.output.trim() }],
      }
    }))

    registrations.push(await context.session.hook("compaction", async (event) => {
      const output = { context: [] as string[] }
      await hooks["experimental.session.compacting"]?.({ sessionID: event.sessionID }, output)
      for (const text of output.context) event.system.push({ type: "text", text })
    }))

    registrations.push(await context.tool.transform((editor) => {
      for (const [name, definition] of Object.entries(hooks.tool ?? {})) {
        editor.add({
          name,
          description: definition.description,
          input: schema.object(definition.args),
          options: { codemode: false },
          async execute(args, toolContext) {
            let directory: string
            try {
              directory = (await sessionDirectory(toolContext.sessionID)).directory
            } catch {
              return { content: JSON.stringify({ ok: false, error: "Could not resolve this session's project directory." }) }
            }
            const content = await definition.execute(args, { directory, sessionID: toolContext.sessionID })
            return { content }
          },
        })
      }
    }))

    events = (async () => {
      try {
        for await (const event of context.event.subscribe({ signal: controller.signal })) {
          if (event.type !== "session.status") continue
          const data = event.data as { status: { type: string }; sessionID: string }
          if (data.status.type === "idle") await hooks.event({ event: { type: "session.idle", properties: { sessionID: data.sessionID } } })
        }
      } catch {
        // Unloading or losing the event stream must not break an agent turn.
      }
    })()
    return dispose
  } catch (error) {
    await dispose()
    throw error
  }
}
