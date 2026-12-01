// Tax-advisor recheck for OpenCode. The agent's edit rules are `ask`; this plugin runs the
// installed recheck on the pending change and upgrades a clean write to `allow`. Anything
// else (a problem, an error, a timeout, missing details) is `deny`, never a left-over `ask`.
// With this plugin missing, an unattended run rejects the write instead of writing it.
import { spawnSync } from "node:child_process"

const MARKER = "[tax-advisor-recheck] blocked:"
const TOOLS = ["edit", "write", "patch"]
const COULD_NOT_RUN = "recheck could not run; ask the user"

type Change = { path: string; kind: "diff" | "delete" | "check"; diff?: string }
type Verdict = { ok: boolean; problems: string[] }

// session id -> workspace-relative path -> problems the post-write check found
const pending = new Map<string, Map<string, string[]>>()

// Throws when the recheck could not run or gave no usable verdict.
function runRecheck(root: string, changes: Change[]): Verdict {
  const run = spawnSync("python3", [".tax-advisor/taxcalc_recheck.py"], {
    cwd: root,
    input: JSON.stringify({ root, changes }),
    encoding: "utf8",
    timeout: 20000,
  })
  if (run.error) throw run.error
  if (run.status !== 0) throw new Error("recheck exited with status " + String(run.status))
  const out = JSON.parse(String(run.stdout).trim())
  if (!out || typeof out !== "object" || typeof out.ok !== "boolean") throw new Error("no verdict")
  if (!Array.isArray(out.problems) || !out.problems.every((p: unknown) => typeof p === "string")) {
    throw new Error("no problem list")
  }
  const clean = out.ok === true && out.problems.length === 0
  if (!clean && out.problems.length === 0) out.problems = ["the recheck blocked this change without a reason"]
  return { ok: clean, problems: out.problems }
}

function relative(root: string, path: string): string {
  const base = root.replace(/\\/g, "/").replace(/\/+$/, "") + "/"
  let p = path.replace(/\\/g, "/")
  if (p.startsWith(base)) p = p.slice(base.length)
  return p.replace(/^(\.\/)+/, "")
}

// `unreadable` names the first files[] entry that could not become a change (a path, or "a file").
function changesFrom(metadata: any): { changes: Change[]; unreadable: string | null } {
  // A files value that is present but not a list could hide a change: never fall back past it.
  if (metadata && metadata.files !== undefined && !Array.isArray(metadata.files)) return { changes: [], unreadable: "a file" }
  const files = metadata && Array.isArray(metadata.files) ? metadata.files : []
  const out: Change[] = []
  let unreadable: string | null = null
  for (const entry of files) {
    if (!entry || typeof entry.file !== "string" || entry.file === "") {
      if (unreadable === null) unreadable = "a file"
    } else if (entry.status === "deleted") {
      out.push({ path: entry.file, kind: "delete" })
    } else if (typeof entry.patch === "string") {
      out.push({ path: entry.file, kind: "diff", diff: entry.patch })
    } else if (unreadable === null) {
      unreadable = entry.file
    }
  }
  if (files.length === 0 && metadata && typeof metadata.filepath === "string" && typeof metadata.diff === "string") {
    out.push({ path: metadata.filepath, kind: "diff", diff: metadata.diff })
  }
  return { changes: out, unreadable }
}

// Paths a finished write touched, minus files that no longer exist (deleted or moved away).
function touchedBy(input: any): string[] {
  if (input && typeof input.filePath === "string") return [input.filePath]
  const text = input && typeof input.patchText === "string" ? input.patchText : ""
  const paths: string[] = []
  const gone = new Set<string>()
  let lastUpdate = ""
  for (const match of text.matchAll(/^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+?)\s*$/gm)) {
    const path = match[1]
    if (match[0].startsWith("*** Delete File")) gone.add(path)
    if (match[0].startsWith("*** Update File")) lastUpdate = path
    if (match[0].startsWith("*** Move to") && lastUpdate) gone.add(lastUpdate)
    if (!paths.includes(path)) paths.push(path)
  }
  return paths.filter((path) => !gone.has(path))
}

function pendingFor(sessionID: unknown): Map<string, string[]> {
  const merged = new Map<string, string[]>()
  for (const [id, files] of pending) {
    if (typeof sessionID === "string" && id !== sessionID) continue
    for (const [path, problems] of files) merged.set(path, problems)
  }
  return merged
}

function forget(sessionID: unknown, path: string) {
  for (const [id, files] of pending) {
    if (typeof sessionID === "string" && id !== sessionID) continue
    files.delete(path)
  }
}

export default {
  id: "tax-advisor-recheck",
  async setup(ctx: any) {
    const root: string = ctx.location.directory

    await ctx.permission.hook("evaluate", (event: any) => {
      if (event.agent !== "tax-advisor") return
      if (event.action !== "edit") return
      if (event.effect !== "ask") return
      try {
        const { changes, unreadable } = changesFrom(event.metadata)
        if (unreadable !== null) {
          event.effect = "deny"
          event.message = MARKER + "\n- could not read the change details for " + unreadable + "; ask the user"
          return
        }
        if (changes.length === 0) {
          event.effect = "deny"
          event.message = MARKER + "\n- no change details to check; ask the user"
          return
        }
        // The resources are the files OpenCode will write; without them coverage can't be checked.
        if (!Array.isArray(event.resources) || event.resources.length === 0) {
          event.effect = "deny"
          event.message = MARKER + "\n- could not tell which files this write changes; ask the user"
          return
        }
        const touched = new Set(changes.map((change) => relative(root, change.path)))
        const resources: unknown[] = event.resources
        for (const resource of resources) {
          if (typeof resource !== "string" || !touched.has(relative(root, resource))) {
            event.effect = "deny"
            event.message =
              MARKER + "\n- could not read the change details for " + (typeof resource === "string" ? resource : "a file") + "; ask the user"
            return
          }
        }
        const stale = [...pendingFor(event.sessionID)].filter(([path]) => !touched.has(path))
        const verdict = runRecheck(root, changes)
        if (verdict.ok && stale.length === 0) {
          for (const path of touched) forget(event.sessionID, path)
          event.effect = "allow"
          return
        }
        let message = MARKER
        if (stale.length > 0) {
          message += "\nfix these first:"
          for (const [path, problems] of stale) for (const problem of problems) message += "\n- " + path + ": " + problem
        }
        if (!verdict.ok) {
          if (stale.length > 0) message += "\nthis write also:"
          for (const problem of verdict.problems) message += "\n- " + problem
        }
        event.effect = "deny"
        event.message = message
      } catch (error) {
        event.effect = "deny"
        event.message = MARKER + "\n- " + COULD_NOT_RUN
      }
    })

    await ctx.tool.hook("execute.after", (event: any) => {
      if (event.agent !== "tax-advisor") return
      if (event.status !== "completed") return
      if (!TOOLS.includes(event.tool)) return
      let paths: string[] = []
      try {
        paths = touchedBy(event.input).map((path) => relative(root, path))
      } catch (error) {
        return
      }
      for (const path of paths) {
        const sessionID = typeof event.sessionID === "string" ? event.sessionID : ""
        let problems: string[]
        try {
          const verdict = runRecheck(root, [{ path, kind: "check" }])
          problems = verdict.ok ? [] : verdict.problems
        } catch (error) {
          problems = [COULD_NOT_RUN]
        }
        if (!pending.has(sessionID)) pending.set(sessionID, new Map())
        const files = pending.get(sessionID)!
        if (problems.length === 0) files.delete(path)
        else files.set(path, problems)
      }
    })
  },
}
