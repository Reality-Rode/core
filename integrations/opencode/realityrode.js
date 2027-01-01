// The OpenCode side of RealityRode. It passes events to `pipeline.opencode_hook` and adds the role to each request.
import { execFile } from "node:child_process"
import { readFileSync, rmSync, statSync, writeFileSync } from "node:fs"
import { dirname, join } from "node:path"

const TOOLS = { bash: "Bash", edit: "Edit", write: "Write" }
// Built-in tools that change nothing need no check and no record. An agent that `task` starts has its own role.
const READING = new Set(["codesearch", "glob", "grep", "invalid", "list", "list_mcp_resource_templates", "list_mcp_resources",
  "lsp", "plan_enter", "plan_exit", "question", "read", "read_mcp_resource", "skill", "task", "todoread", "todowrite", "webfetch", "websearch"])
// What a chat waits for. The dashboard shows it.
const NOTICES = { "permission.asked": "permission_prompt", "permission.replied": "permission_closed",
  "question.asked": "question_asked", "question.replied": "question_closed", "question.rejected": "question_closed" }
const FORKED = / \(fork #\d+\)$/ // OpenCode marks a copied chat only in its title.
const STEP = 10_000 // Tokens. The size of the conversation is checked again after this much growth.
const POSIX = /(^|[\\/])(ba|z)?sh(\.exe)?$/i
const quoted = (part, posix) => /^[\w@%+=:,./-]+$/.test(part) ? part : `'${part.replaceAll("'", posix ? `'"'"'` : "''")}'`

export const create = (launcher) => async ({ client, directory }) => {
  const sessions = new Map()
  const running = new Set()
  const commands = new Set()
  const env = { ...process.env }

  const hook = (name, event) => {
    const answer = new Promise((resolve) => {
      const child = execFile(launcher[0], [...launcher.slice(1), "hook", name],
        { cwd: directory, env, timeout: 60_000, windowsHide: true, maxBuffer: 16 * 1024 * 1024 }, (error, stdout) => {
          try {
            resolve(JSON.parse(stdout))
          } catch {
            const reason = error?.code ?? error?.signal ?? "no answer"
            resolve({ failed: true, systemMessage: `RealityRode is not active: its Python program failed (${reason}). Repeat the setup.` })
          }
        })
      child.stdin.on("error", () => {}) // The program may have failed to start, which is reported above.
      child.stdin.end(JSON.stringify({ cwd: directory, ...event, hook_event_name: name }))
    })
    running.add(answer)
    return answer.finally(() => running.delete(answer))
  }

  // Without them the session still works, and the health check names the problem.
  const agents = () => new Promise((resolve) => execFile(launcher[0], [...launcher.slice(1), "agents"],
    { cwd: directory, env, timeout: 30_000, windowsHide: true }, (_, stdout) => {
      try {
        resolve(JSON.parse(stdout))
      } catch {
        resolve({})
      }
    }))

  const show = async (reply) => {
    if (!reply.systemMessage) return
    // Without the terminal interface nobody sees this. The model is told as well.
    await client.tui.showToast({ body: { message: reply.systemMessage, variant: "warning" } }).catch(() => {})
  }

  const used = (id, session, tool, callID, args) => ({
    ...named(id, session), tool_name: TOOLS[tool] ?? tool, tool_use_id: callID, call_folder: args?.workdir,
    tool_input: { command: args?.command ?? args?.patchText, file_path: args?.filePath },
  })

  // An agent has its own session. Its records belong to the session that the user started.
  const owner = async (id) => {
    for (;;) {
      const { data } = await client.session.get({ path: { id } })
      if (!data) return
      if (!data.parentID) return { id, forked: FORKED.test(data.title) }
      id = data.parentID
    }
  }

  // Send the counts of finished replies along, and keep them until they are saved.
  const report = async (name, id, session, event) => {
    // OpenCode does not wait for events. An old size that is read during a compaction would bring the warning back.
    if (name !== "SessionStart") await session.compacting
    const usage = session.usage.splice(0)
    const reply = await hook(name, { ...named(id, session), forked: session.forked, ...event, usage })
    if (!reply.usage_saved) session.usage.unshift(...usage)
    return reply
  }

  const measure = (session, info) => {
    if (info.role !== "assistant" || !info.time.completed || session.measured?.has(info.id)) return
    session.measured = (session.measured ?? new Set()).add(info.id)
    const { id, tokens, modelID: model, providerID: provider } = info
    session.usage.push({ id, at: info.time.completed, model, provider, summary: info.summary === true, tokens })
    if (!info.summary) session.size = tokens.input + tokens.cache.read + tokens.cache.write
  }

  const written = (session) => {
    try {
      return statSync(session.file).mtimeMs
    } catch {}
  }

  const named = (id, session) => session.owner === id ? { session_id: id } : { session_id: session.owner, agent_id: id }

  return {
    config: async (config) => {
      if (config.shell) env.SHELL = config.shell // The session notes hold commands for this shell.
      const posix = process.platform !== "win32" || POSIX.test(env.SHELL ?? "")
      const doctor = [...launcher, "doctor"].map((part) => quoted(part.replaceAll("\\", "/"), posix)).join(" ")
      // PowerShell needs this before a quoted program.
      const call = !posix && doctor.startsWith("'") ? "& " : ""
      config.mcp = { "realityrode-knowledge": { type: "local", command: [...launcher, "knowledge"] }, ...config.mcp }
      config.agent = { ...config.agent }
      for (const [name, agent] of Object.entries(await agents())) config.agent[name] = { ...agent, ...config.agent[name] }
      config.command = { ...config.command }
      for (const name of ["check", "complete"]) {
        const [, description, template] = readFileSync(new URL(`commands/${name}.md`, import.meta.url), "utf8")
          .replaceAll("\r\n", "\n").match(/^---\ndescription: (.+)\n---\n\n([^]+)$/)
        config.command[`realityrode-${name}`] = {
          description, template: template.replaceAll("{doctor}", () => call + doctor),
        }
      }
    },

    "command.execute.before": async ({ command, sessionID }) => {
      if (command.startsWith("realityrode-")) commands.add(sessionID)
    },

    "chat.message": async (_, { message, parts }) => {
      const id = message.sessionID
      const command = commands.delete(id)
      let session = sessions.get(id)
      const first = !session?.owner
      if (first) {
        const main = await owner(id)
        sessions.set(id, session = { owner: main?.id, forked: main?.forked, usage: [] })
      }
      if (!session.owner) {
        session.notice = "RealityRode is not active: OpenCode did not return this session. Tell the user, who can send the message again."
        return show({ systemMessage: session.notice })
      }
      const main = session.owner === id
      if (first && main) await show(await hook("SessionStart", { session_id: id, source: "startup" }))
      const reply = await report(main ? "UserPromptSubmit" : "SubagentStart", id, session, {
        provider: message.model?.providerID,
        // The text of RealityRode's own commands must not choose the role.
        ...(main ? { prompt: command ? "" : parts.filter((part) => part.type === "text" && !part.synthetic).map((part) => part.text).join("\n") }
          : { agent_type: message.agent }),
      })
      session.file = reply.context_file ?? session.file
      session.waiting = reply.waiting_file ?? session.waiting
      session.notice = reply.hookSpecificOutput?.additionalContext ?? (reply.context_file ? undefined : reply.systemMessage)
      session.noticed = written(session)
      await show(reply)
    },

    "experimental.chat.system.transform": async ({ sessionID }, { system }) => {
      const session = sessions.get(sessionID)
      if (!session) return
      if (session.file) {
        try {
          system.push(readFileSync(session.file, "utf8"))
        } catch {
          system.push("RealityRode is not active: the role's instructions could not be read. Tell the user.")
        }
      }
      // The file is new after a change of task or role, so the notice is out of date.
      if (session.notice && session.noticed === written(session)) system.push(session.notice)
    },

    // An error thrown here stops the call, and the model sees its text.
    "tool.execute.before": async ({ tool, sessionID, callID }, { args }) => {
      if (READING.has(tool)) return
      const session = sessions.get(sessionID)
      if (!session?.owner) throw new Error("RealityRode is not active in this session, so this call was not checked and did not run. Tell the user.")
      const reply = await report("PreToolUse", sessionID, session, used(sessionID, session, tool, callID, args))
      if (reply.failed) throw new Error(`${reply.systemMessage} The role's limits could not be checked, so this call did not run. Tell the user.`)
      const { permissionDecision, permissionDecisionReason } = reply.hookSpecificOutput ?? {}
      if (permissionDecision === "deny") throw new Error(permissionDecisionReason)
      await show(reply)
    },

    "tool.execute.after": async ({ tool, sessionID, callID, args }, output) => {
      const session = sessions.get(sessionID)
      if (!session?.owner) return
      const reading = READING.has(tool)
      if (reading && Math.abs((session.size ?? 0) - (session.watched ?? 0)) < STEP) return
      session.watched = session.size
      const reply = await report("PostToolUse", sessionID, session, { ...used(sessionID, session, tool, callID, args), reading })
      const notice = reply.hookSpecificOutput?.additionalContext
      if (notice && typeof output?.output === "string") output.output += `\n\n${notice}`
      else if (notice && Array.isArray(output?.content)) output.content.push({ type: "text", text: notice }) // From another server.
      await show(reply)
    },

    event: async ({ event }) => {
      const info = event.properties?.info
      const id = event.properties?.sessionID ?? info?.sessionID ?? info?.id
      const session = sessions.get(id)
      if (!session?.owner) return
      const main = session.owner === id
      if (NOTICES[event.type]) {
        // One after another, so that a quick answer cannot be overtaken by its question.
        // An agent's prompts belong to the chat that the user sees, and several can be open at once.
        const chat = sessions.get(session.owner) ?? session
        const open = chat.open ??= new Map()
        const { id: asked, requestID } = event.properties
        if (event.type.endsWith(".asked")) open.set(asked, { id, kind: event.type.split(".")[0] })
        else open.delete(requestID)
        const kinds = [...open.values()].map((prompt) => prompt.kind)
        const notice = { ...named(id, session), notification_type: NOTICES[event.type],
          still_open: kinds.includes("question") ? "question" : kinds[0] }
        chat.notices = Promise.resolve(chat.notices).then(() => hook("Notification", notice))
        await chat.notices
      }
      if (event.type === "message.updated") measure(session, info)
      if (event.type === "session.compacted") {
        session.size = session.watched = 0
        session.compacting = report("SessionStart", id, session, { source: "compact" })
        await show(await session.compacting)
      }
      if (event.type === "session.idle" || event.type === "session.deleted") {
        // A prompt of a stopped agent can end without an answer.
        const open = sessions.get(session.owner)?.open
        for (const [asked, prompt] of open ?? []) if (main || prompt.id === id) open.delete(asked)
      }
      if (event.type === "session.idle") await show(await report(main ? "Stop" : "SubagentStop", id, session, {}))
      if (event.type === "session.deleted") {
        sessions.delete(id)
        if (main) await hook("SessionEnd", { session_id: id })
      }
    },

    dispose: async () => {
      await Promise.all(running)
      // The user may have stopped OpenCode during its work.
      await Promise.all([...sessions].filter(([, session]) => session.usage.length)
        .map(([id, session]) => report(session.owner === id ? "Stop" : "SubagentStop", id, session, {})))
      for (const [id, session] of sessions) {
        // The next session then records unfinished work. A resumed session removes this mark.
        if (session.owner !== id || !session.file) continue
        try {
          if (session.waiting) rmSync(session.waiting, { force: true }) // A closed chat waits for nothing.
        } catch {}
        try {
          writeFileSync(join(dirname(session.file), "ended"), "")
        } catch {} // The folder may have been removed. The other sessions still need their mark.
      }
    },
  }
}
