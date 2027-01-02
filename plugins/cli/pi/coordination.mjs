import {setTimeout as delay} from "node:timers/promises"

// One owner per parent session. Never acknowledge deliveries on behalf of the model.
export function coordinationDriver(run, report, fail) {
  const tasks = new Map()
  async function listen(name, signal) {
    const args = [name,"--wait",name === "poll" ? "300" : "6180"]
    let last
    while (!signal.aborted) {
      const value = await run(args,signal)
      if (signal.aborted || value.status === "stopped") return
      if (name === "heartbeat") continue
      if (value.status === "idle" && value.wait === false) return
      if (["idle","retry"].includes(value.status)) {
        last = undefined
        continue
      }
      // Unacknowledged messages and blocked reports can return immediately.
      const key = value.message_id ?? JSON.stringify([value.status,value.seat,value.kind,
        value.kind === "report" ? value.id : undefined,
        value.blocked?.map(row=>[row.seat,row.identity,row.liveness,row.activeness,row.pending,row.subjects,row.recovery]),
        value.unknown?.map(row=>[row.seat,row.identity,row.liveness,row.activeness,row.pending,row.subjects,row.recovery,row.diagnostic]),
        value.joining?.map(row=>[row.seat,row.invitation,row.remaining===0]),value.main_work,value.diagnostics])
      if (last !== key) report(value)
      if (value.status === "done") return
      last = key
      await delay(1000,undefined,{signal})
    }
  }
  function sync(state) {
    for (const name of ["heartbeat","poll"]) {
      const current = tasks.get(name)
      if (!state[name]) {
        current?.controller.abort()
        continue
      }
      if (current && !current.controller.signal.aborted) continue
      const controller = new AbortController()
      const done = listen(name,controller.signal)
        .catch(error=>{if(!controller.signal.aborted) fail(error)})
        .finally(()=>{if(tasks.get(name)?.controller===controller) tasks.delete(name)})
      tasks.set(name,{controller,done})
    }
  }
  async function shutdown() {
    sync({})
    await Promise.all([...tasks.values()].map(task=>task.done))
  }
  return {sync,shutdown}
}

// A follow-up can arrive after the model already handled the delivery through a tool.
export function pollInbox() {
  const pending = new Map()
  return {
    put(value) {
      // A poll returns all unread communications. Only assignments need separate slots.
      const key = value.kind === "assignment" ? value.message_id :
        value.message_id || value.kind === "delivery" ? "messages" : "status"
      pending.set(key,value)
    },
    sync(state) {
      if (!state.poll) pending.clear()
      else if (pending.get("status")?.status === "done") pending.delete("status")
      if (state.poll && state.unread) {
        for (const [key,value] of pending)
          if (key !== "status" && !(value.message_id ?? value.id).split(",").some(id=>state.unread.includes(id))) pending.delete(key)
      }
    },
    take() {
      if (!pending.size) return
      const updates = [...pending.values()]
      pending.clear()
      const body=JSON.stringify(updates)
      if (body.length>8000) return "Large coordination update. Read cli coordination poll before acknowledging. "+
        JSON.stringify(updates.slice(0,8).map(({message_id,assignment_id})=>({message_id,assignment_id})))
      return "Coordination updates. Complete assignments after the work. Only acknowledge actual message IDs from your poll. " +
        body
    }
  }
}
