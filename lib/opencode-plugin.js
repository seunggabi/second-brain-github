// Written by second-brain-github setup. Change it with setup --recall-in opencode, --capture-in opencode, --no-recall or --no-capture.
// Plugin API of OpenCode 2.7.0: https://opencode.ai/docs/build/plugins/server/
import { execFile } from "node:child_process"

const [file, ...args] = __COMMAND__
const EVENTS = __EVENTS__
const RECALL = ["session.created", "session.compaction.ended"]
const CAPTURE = ["session.execution.started", "session.execution.succeeded", "session.execution.failed", "session.execution.interrupted",
  "session.compaction.started", "session.moved", "session.archived", "session.deleted"]
// OpenCode has no event for the end of a session, so a session that is quiet for so long counts as finished.
const QUIET = 30 * 60_000
const MESSAGES = 20

/** Run hook.py and return its output, or "" after a failure, whose reason hook.py writes to its log. */
const hook = (event, input) => new Promise((resolve) => {
  const child = execFile(file, [...args, event], { timeout: 10_000, maxBuffer: 1_000_000 }, (error, output) => resolve(error ? "" : output))
  child.stdin.on("error", () => {})
  child.stdin.end(JSON.stringify(input))
})

export default {
  id: "second-brain",
  setup(ctx) {
    const stop = new AbortController(), folder = ctx.location.directory
    // The typed messages of each open session, and the sessions that were in more than one folder.
    const open = new Map(), moved = new Set()
    // The stream holds the sessions of every folder, and each folder has its own copy of this plugin.
    const ours = ({ parentID, location }) => !parentID && location.directory === folder

    const recall = async (sessionID, source) => {
      const output = await hook("start", { session_id: sessionID, cwd: folder, source })
      const text = output && JSON.parse(output).hookSpecificOutput.additionalContext
      // Without resume: false the notes alone would start an answer.
      if (text) await ctx.session.synthetic({ sessionID, text, description: "Notes from second brain", resume: false })
    }

    const forget = (sessionID) => {
      const session = open.get(sessionID)
      clearTimeout(session?.timer)
      open.delete(sessionID)
      return session
    }
    const pause = (sessionID) => {
      const session = open.get(sessionID)
      clearTimeout(session?.timer)
      if (session) session.timer = undefined
    }
    const finish = async (sessionID) => {
      const session = forget(sessionID)
      if (session?.rows.length) await hook("end", { session_id: sessionID, cwd: folder, messages: session.rows.map(({ id, ...row }) => row), forks: session.forks })
    }
    // The sessions that this one was forked from, the nearest first.
    const origins = async (session) => {
      const found = []
      while (session?.fork && found.length < 10) {
        found.push(session.fork.sessionID)
        session = await ctx.session.get({ sessionID: found.at(-1) }).catch(() => undefined)
      }
      return found
    }
    const read = async (sessionID, forks) => {
      const messages = await ctx.session.context({ sessionID })
      const before = forget(sessionID)
      // A message does not name its folder, so a session that was in another one is never saved.
      if (messages.some(({ type }) => type === "location-switched")) moved.add(sessionID)
      if (moved.has(sessionID)) return
      const typed = messages.filter(({ type }) => type === "user")
        // hook.py leaves out a message over 20,000 characters, which can take two units each here, and reads 5,000,000 in all.
        .map(({ id, text }) => ({ id, type: "user", cwd: folder, message: { content: text.trim().slice(0, 40_002) } }))
      // The context starts at the last compaction, so the messages before it come from the last look.
      const gone = messages.some(({ type }) => type === "compaction")
        ? (before?.rows ?? []).filter((row) => !typed.some(({ id }) => id === row.id)) : []
      open.set(sessionID, { rows: [...gone, ...typed].slice(-MESSAGES), forks })
    }
    const capture = async (type, sessionID) => {
      if (type === "session.moved") moved.add(sessionID)
      if (type === "session.moved" || type === "session.deleted") return forget(sessionID)
      if (type === "session.execution.started") return pause(sessionID)
      if (type === "session.archived") return finish(sessionID)
      const session = await ctx.session.get({ sessionID })
      if (!ours(session)) return forget(sessionID)
      const quiet = type !== "session.compaction.started" || open.get(sessionID)?.timer
      await read(sessionID, await origins(session))
      const now = open.get(sessionID)
      // A compaction in the middle of a turn does not make the session quiet.
      if (!now || !quiet) return
      now.timer = setTimeout(() => finish(sessionID).catch(() => {}), QUIET)
      now.timer.unref?.()
    }

    let queue = Promise.resolve()
    const handle = async ({ type, data }) => {
      const { sessionID } = data
      if (type === "session.created") return ours(data) && recall(sessionID, "startup")
      if (type === "session.compaction.ended") return ours(await ctx.session.get({ sessionID })) && recall(sessionID, "compact")
      // One after the other, so that an older look at a session never replaces a newer one.
      queue = queue.then(() => capture(type, sessionID)).catch(() => {})
    }
    const listen = async () => {
      const types = [...(EVENTS.includes("start") ? RECALL : []), ...(EVENTS.includes("end") ? CAPTURE : [])]
      for await (const event of ctx.event.subscribe({ types, signal: stop.signal })) handle(event).catch(() => {})
    }
    listen().catch(() => {})
    return async () => {
      stop.abort()
      await queue
      await Promise.all([...open.keys()].map(finish))
    }
  },
}
