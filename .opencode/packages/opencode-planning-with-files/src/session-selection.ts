import * as crypto from "node:crypto"
import * as fs from "node:fs"
import * as os from "node:os"
import * as path from "node:path"
import { isRealDir, isRegularFile, resolvePlan, slugIsValid } from "./core.js"

export const SELECTION_NOTICE =
  "[planning-with-files] Multiple plans are available. Call pwf_select with a plan_id for this session or set PLAN_ID=<slug>."

export type Binding = {
  selector: string
  source: "pwf_select" | "PLAN_ID" | "automatic"
  guidance: string
}

/** Describe the actual resolved directory. Never quote an unvalidated pin in a prompt. */
export function describeBinding(root: string, dir: string, saved: boolean, pin: string): Binding {
  // The selector for a legacy root is ".". A named plan can literally be called "root".
  const selector = path.resolve(dir) === path.resolve(root) ? "." : path.basename(dir)
  const source = saved ? "pwf_select" : pin ? "PLAN_ID" : "automatic"
  const lines = [
    `OpenCode (${source}=${selector}). Use pwf_status.plan_dir for all three files and as verify-plan.py --expect-dir.`,
  ]
  if (saved && (selector === "." || pin !== selector)) {
    lines.push(pin ? "PLAN_ID differs." : "PLAN_ID is unset.")
    lines.push(selector === "."
      ? "Use the explicit path in the project root or stop."
      : `For shell helpers set PLAN_ID=${selector} per call and confirm the same directory or stop.`)
  }
  return { selector, source, guidance: lines.join(" ") }
}

export function resolveSelection(root: string, planId: string): string | null {
  if (planId === ".") return isRegularFile(path.join(root, "task_plan.md")) ? root : null
  if (!slugIsValid(planId) || !isRealDir(path.join(root, ".planning"))) return null
  return resolvePlan(root, { planId }, {}).planDir
}

export function selectablePlanIds(root: string): string[] {
  const planning = path.join(root, ".planning")
  const ids = isRealDir(planning) ? fs.readdirSync(planning).filter(id => resolveSelection(root, id)).sort() : []
  if (resolveSelection(root, ".")) ids.unshift(".")
  return ids
}

// Keep bindings outside the checkout. The host supplies the session identity;
// a repository or a model-supplied argument cannot choose the record name.
function recordPath(sessionID: string, create: boolean): string {
  const stateHome = process.env.XDG_STATE_HOME || path.join(os.homedir(), ".local", "state")
  if (!path.isAbsolute(stateHome)) throw new Error("OpenCode state directory must be absolute")
  if (create) fs.mkdirSync(stateHome, { recursive: true, mode: 0o700 })
  let directory = stateHome
  for (const component of ["opencode", "planning-with-files", "sessions"]) {
    directory = path.join(directory, component)
    if (create) {
      try { fs.mkdirSync(directory, { mode: 0o700 }) } catch (error) {
        if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error
      }
    }
    const stat = fs.lstatSync(directory)
    if (!stat.isDirectory() || stat.isSymbolicLink()) throw new Error("Unsafe session selection directory")
  }
  const key = crypto.createHash("sha256").update(sessionID).digest("hex")
  return path.join(directory, key + ".json")
}

export function loadSelection(root: string, sessionID?: string): string | undefined {
  if (!sessionID) return undefined
  let contents: string
  try {
    const file = recordPath(sessionID, false)
    const stat = fs.lstatSync(file)
    if (!stat.isFile() || stat.isSymbolicLink() || stat.nlink !== 1 || stat.size > 16384) {
      throw new Error("Unsafe session selection record")
    }
    contents = fs.readFileSync(file, "utf8")
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return undefined
    throw error
  }
  const record = JSON.parse(contents)
  if (record?.version !== 1 || record.root !== fs.realpathSync(root) ||
      typeof record.plan !== "string" || (record.plan !== "." && !slugIsValid(record.plan))) {
    throw new Error("The session selection is invalid or belongs to a different project")
  }
  return record.plan
}

export function saveSelection(root: string, sessionID: string, plan: string): void {
  if (!plan) {
    try { fs.unlinkSync(recordPath(sessionID, false)) } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error
    }
    return
  }
  const file = recordPath(sessionID, true)
  const temporary = file + "." + crypto.randomUUID() + ".tmp"
  const data = JSON.stringify({ version: 1, root: fs.realpathSync(root), plan })
  const fd = fs.openSync(temporary, "wx", 0o600)
  try {
    try { fs.writeFileSync(fd, data, "utf8") } finally { fs.closeSync(fd) }
    if (!isRealDir(path.dirname(file))) throw new Error("Unsafe session selection directory")
    fs.renameSync(temporary, file)
  } finally {
    fs.rmSync(temporary, { force: true })
  }
}
