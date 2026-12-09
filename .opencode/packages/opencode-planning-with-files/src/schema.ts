import { z } from "zod"

// OpenCode 1.x stores tool argument descriptions in its own Zod registry.
// Reuse that instance when the host provides it. A standalone or v2 install
// needs only the adapter's direct Zod dependency.
const hostToolModule = "@opencode-ai/plugin/tool"

async function loadSchema(): Promise<typeof z> {
  let moduleURL: string
  try {
    moduleURL = import.meta.resolve(hostToolModule)
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ERR_MODULE_NOT_FOUND") return z
    throw error
  }
  return (await import(moduleURL)).tool.schema
}

let schema: Promise<typeof z> | undefined
export function toolSchema(): Promise<typeof z> {
  return schema ??= loadSchema()
}

// The legacy SDK includes its exact Zod minor in its public type. The host
// supplies that version at runtime, so the public tool shape must allow it.
export async function initArguments(): Promise<Record<"name" | "mode" | "template", any>> {
  const schema = await toolSchema()
  return {
    name: schema.string().optional().describe("Optional plan name (creates .planning/<date>-<slug>/)"),
    mode: schema.string().optional().describe("Optional v3 mode: autonomous or gated"),
    template: schema.string().optional().describe("default or analytics"),
  }
}

export async function selectArguments(): Promise<Record<"plan_id", any>> {
  const schema = await toolSchema()
  return {
    plan_id: schema.string().optional().describe("Omit to list, pass a named plan ID or . for the project root, or an empty string to clear."),
  }
}
