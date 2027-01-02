import { notice } from "./advisories.mjs"

const record = "bootgear-worker"
const busy = new Set(["running", "waiting", "idle"])

// Pi queues steering after the input hook returns. The extension API exposes
// the queue through hasPendingMessages(), without a queue-change event.
function watchInput(ctx, wake) {
  if (!ctx?.hasPendingMessages) return
  return setInterval(() => {
    if (ctx.hasPendingMessages()) wake()
  }, 50)
}

async function bounded(promise, seconds, signal, ctx) {
  signal?.throwIfAborted()
  if (ctx.hasPendingMessages?.()) return
  let timer, abort, input
  try {
    await Promise.race([promise, new Promise((resolve, reject) => {
      input = watchInput(ctx, resolve)
      timer = setTimeout(resolve, seconds * 1000)
      abort = () => reject(signal.reason)
      signal?.addEventListener("abort", abort, {once:true})
    })])
  } finally {
    clearInterval(input)
    clearTimeout(timer)
    signal?.removeEventListener("abort", abort)
  }
}

// Each handle belongs to one parent. Never recover a live session from copied history.
export function workerPool(pi, {open, canComplete, onStatus, pendingQuestions=()=>[], maxWorkers = Number(process.env.BOOTGEAR_PI_MAX_WORKERS ?? 4)}) {
  if (!Number.isSafeInteger(maxWorkers) || maxWorkers < 1) throw Error("Invalid BOOTGEAR_PI_MAX_WORKERS")
  let limit = maxWorkers
  let opening = 0
  const handles = new Map()
  const describe = row => {
    const questions=pendingQuestions(row.id)
    return questions.length ? {...row,questions} : {...row}
  }
  const rows = () => Array.from(handles.values(), h => describe(h.row))
  const active = () => rows().filter(row => handles.get(row.id).pending || busy.has(row.status))
  let closing = false
  const listeners = new Set()
  function showWorkers(ctx) {
    const workers = active().map(row => row.role + " " + row.status)
    ctx.ui?.setStatus("bootgear-workers", workers.length ? "Bootgear · " + workers.join(", ") : undefined)
  }
  function changed() {
    for (const listener of listeners) listener()
  }
  function waitForChange(signal, ctx) {
    if (signal?.aborted || ctx?.hasPendingMessages?.()) return Promise.resolve()
    return new Promise(resolve => {
      const input = watchInput(ctx, finish)
      function finish() {
        clearInterval(input)
        listeners.delete(finish)
        signal?.removeEventListener("abort", finish)
        resolve()
      }
      listeners.add(finish)
      signal?.addEventListener("abort", finish, {once:true})
    })
  }

  function restore(ctx) {
    closing = false
    limit = maxWorkers
    for (const entry of ctx.sessionManager.getBranch()) {
      if (entry.type === "custom" && entry.customType === "bootgear-worker-limit" &&
          Number.isSafeInteger(entry.data?.count) && entry.data.count > 0)
        limit = Math.min(maxWorkers,entry.data.count)
      if (entry.type !== "custom" || entry.customType !== record) continue
      const row = entry.data
      if (row.parentSessionId !== ctx.sessionManager.getSessionId()) continue
      if (handles.get(row.id)?.session) continue
      handles.set(row.id, {row:busy.has(row.status) ?
        {...row,status:"aborted",error:"Interrupted. Resume this worker."} : {...row}})
    }
  }

  function save(handle) {
    pi.appendEntry(record, {...handle.row})
  }

  function attach(h, session, ctx) {
    h.session = session
    session.subscribe(event => {
      if (event.toolName === "bootgear_question" && ["tool_execution_start","tool_execution_end"].includes(event.type)) {
        h.row.status = event.type === "tool_execution_start" ? "waiting" : "running"
        showWorkers(ctx)
        changed()
      }
      if (event.type === "agent_start") {
        h.settled = false
        h.row.status = "running"
        h.failure = undefined
      }
      if (event.type === "message_end" && event.message.role === "assistant") {
        if (event.message.stopReason === "error") h.failure = event.message.errorMessage || "Model error"
        if (event.message.stopReason === "aborted") h.cancelled = true
      }
      if (event.type === "agent_settled") {
        h.settled = true
        if (event.aborted) h.cancelled = true
      }
    })
  }

  async function run(h, task, ctx) {
    const {row} = h
    try {
      // Resume is part of this turn. A concurrent wait must include the SDK open.
      if (!h.session) attach(h, await open(ctx, row), ctx)
      const {session} = h
      if (h.cancelled) throw Error("Worker cancelled during resume")
      await session.prompt(task, {expandPromptTemplates:false})
      // Pi can dispatch a second turn after agent_settled. Wait outside the callback.
      await session.waitForIdle()
      if (h.failure) throw Error(h.failure)
      if (!h.cancelled && (!h.settled || !session.isIdle || session.pendingMessageCount))
        throw Error("Worker did not settle with an empty queue")
      const result = session.getLastAssistantText()
      row.result = result?.length > 16000 ?
        result.slice(0,8000) + "\n[Middle omitted. See the worker session file.]\n" + result.slice(-8000) : result
      row.status = h.cancelled ? "aborted" : await canComplete(ctx, row) ? "completed" : "idle"
    } catch (error) {
      row.status = h.cancelled ? "aborted" : "failed"
      row.error = String(error)
    }
    try {
      if (closing) return
      await onStatus?.(ctx, rows())
      if (!h.waiters) pi.sendMessage(notice(record,
        `Worker ${row.role} (${row.id}) ${row.status}. Check pending coordination updates before concluding.\n` +
        (row.error || row.result || ""),
        true), {deliverAs:"followUp",triggerTurn:true})
    } catch (error) {
      row.status = "failed"
      row.error = String(error)
    } finally {
      h.pending = undefined
      if (!closing) showWorkers(ctx)
      changed()
      save(h)
    }
  }

  async function abort(h) {
    if (!h.pending && h.row.status === "idle") {
      h.row.status = "aborted"
      save(h)
      changed()
    }
    if (!h.pending) return
    h.cancelled = true
    await h.session?.abort()
    await h.pending
  }

  async function execute(action, args, ctx, signal) {
    const launch = action === "start" || action === "resume" ||
      (action === "followup" && !handles.get(args.id)?.pending)
    if (!launch) return dispatch(action, args, ctx, signal)
    const running = Array.from(handles.values()).filter(h => h.pending).length
    if (opening + running >= limit)
      throw Error("Pi worker limit reached (" + limit + "). Wait for an active worker to finish.")
    opening++
    try { return await dispatch(action, args, ctx, signal) }
    finally { opening-- }
  }

  async function dispatch(action, args, ctx, signal) {
    if (closing) throw Error("Worker pool is closing")
    const parentSessionId = ctx.sessionManager.getSessionId()
    if (action === "limit") {
      if (!Number.isSafeInteger(args.count) || args.count < 1 || args.count > maxWorkers)
        throw Error("Use a positive worker count up to the maximum of " + maxWorkers)
      limit = args.count
      pi.appendEntry("bootgear-worker-limit",{count:limit})
      return {limit,maximum:maxWorkers}
    }
    if (action === "status" && !args.id) return rows()
    let h = handles.get(args.id)
    if (action === "start") {
      const {role, model, effort} = args
      const profile = {parentSessionId, role, model, effort}
      const session = await open(ctx, profile)
      const id = session.sessionId
      h = {row:{...profile,id,sessionId:id,sessionFile:session.sessionFile}}
      attach(h, session, ctx)
      handles.set(id, h)
    }
    if (!h || h.row.parentSessionId !== parentSessionId) throw Error("Unknown worker")
    if (action === "resume" && (h.session || h.pending))
      throw Error("Worker already loaded or resuming. Use followup.")
    if (action === "wait" && h.pending) {
      h.waiters = (h.waiters ?? 0) + 1
      try { await bounded(h.pending, args.seconds ?? 30, signal, ctx) }
      finally { h.waiters-- }
    }
    if (action === "abort") {
      await abort(h)
      showWorkers(ctx)
    }
    if (["start","followup","resume"].includes(action)) {
      if (action !== "resume" && !h.session) throw Error("Resume this worker first")
      if (h.pending) {
        if (!h.session.isStreaming) throw Error("Wait for the current turn before sending another task")
        await h.session.followUp(args.task)
      } else {
        h.cancelled = h.settled = false
        delete h.row.error
        delete h.row.result
        h.row.status = "running"
        save(h)
        h.pending = Promise.resolve().then(() => run(h, args.task, ctx))
        showWorkers(ctx)
      }
    }
    return [describe(h.row)]
  }

  async function shutdown() {
    closing = true
    await Promise.all(Array.from(handles.values(), async h => {
      try { await abort(h) } finally { h.session?.dispose() }
    }))
    handles.clear()
  }
  return {active, execute, shutdown, restore, waitForChange}
}
