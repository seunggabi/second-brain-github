// Written by second-brain-github setup. Change it with setup --recall-in opencode or setup --no-recall.
// Plugin API of OpenCode 2.7.0: https://opencode.ai/docs/build/plugins/server/
import { execFile } from "node:child_process"

const [file, ...args] = __COMMAND__

/** Ask hook.py for the notes of the project. Every failure means no notes, and hook.py writes the reason to its log. */
const recall = (sessionID, cwd) => new Promise((resolve) => {
  const child = execFile(file, args, { timeout: 10_000, maxBuffer: 1_000_000 }, (error, output) => {
    try {
      resolve(error ? "" : JSON.parse(output).hookSpecificOutput.additionalContext)
    } catch {
      resolve("")
    }
  })
  child.stdin.on("error", () => {})
  child.stdin.end(JSON.stringify({ session_id: sessionID, cwd, source: "startup" }))
})

export default {
  id: "second-brain",
  setup(ctx) {
    const stop = new AbortController()
    const add = async ({ sessionID, parentID, location }) => {
      // The stream holds the sessions of every folder, and each folder has its own copy of this plugin.
      if (parentID || location.directory !== ctx.location.directory) return
      const text = await recall(sessionID, location.directory)
      // Without resume: false the notes alone would start an answer.
      if (text) await ctx.session.synthetic({ sessionID, text, description: "Notes from second brain", resume: false })
    }
    const listen = async () => {
      for await (const event of ctx.event.subscribe({ types: ["session.created"], signal: stop.signal })) {
        add(event.data).catch(() => {})
      }
    }
    listen().catch(() => {})
    return () => stop.abort()
  },
}
