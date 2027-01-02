import test from "node:test"
import assert from "node:assert/strict"
import { workerPool } from "./pool.mjs"

function fixture() {
  const entries = []
  const ctx = {sessionManager:{getSessionId:()=>"parent",getBranch:()=>entries}}
  const idle = Promise.withResolvers()
  const calls = [], messages = []
  let event
  const session = {
    sessionId:"child",sessionFile:"/sessions/child",isIdle:true,isStreaming:true,pendingMessageCount:0,
    subscribe(fn){event=fn},
    async prompt(task){calls.push(task);event({type:"agent_start"});event({type:"agent_settled"})},
    async followUp(task){calls.push(task)},
    waitForIdle:()=>idle.promise,
    getLastAssistantText:()=>"done",
    async abort(){idle.resolve()},dispose(){calls.push("dispose")},
  }
  const pi = {appendEntry:(customType,data)=>entries.push({type:"custom",customType,data}),sendMessage(message,options){messages.push({message,options})}}
  let allowed=true
  const make=(options={})=>workerPool(pi,{maxWorkers:4,...options,open:async()=>session,canComplete:async()=>allowed})
  return {make,ctx,idle,calls,messages,session,emit:value=>event(value),deny:()=>allowed=false}
}

const args={role:"finder",model:"provider/model",effort:"high",task:"check"}
test("settlement waits for deferred work and cancellation leaves the worker running",async()=>{
  const {make,ctx,idle,calls}=fixture()
  const pool=make()
  const [row]=await pool.execute("start",args,ctx)
  assert.equal(row.status,"running")
  const id=row.id
  await pool.execute("followup",{id,task:"again"},ctx)
  assert.deepEqual(calls,["check","again"])
  await assert.rejects(pool.execute("wait",{id},ctx,AbortSignal.abort()),/abort/i)
  assert.equal(pool.active().length,1)
  idle.resolve()
  assert.equal((await pool.execute("wait",{id},ctx))[0].status,"completed")
  await pool.shutdown()
  const next=make()
  next.restore(ctx)
  await next.execute("resume",{id,task:"resume"},ctx)
  assert.equal((await next.execute("wait",{id},ctx))[0].sessionId,"child")
  assert.deepEqual(calls,["check","again","dispose","resume"])
})
test("explicit abort and shutdown preserve interrupted handles",async()=>{
  const {make,ctx,calls}=fixture()
  const pool=make()
  const [{id}]=await pool.execute("start",args,ctx)
  assert.equal((await pool.execute("abort",{id},ctx))[0].status,"aborted")
  await pool.shutdown()
  assert.equal(calls.at(-1),"dispose")
})
test("a question wakes the parent and a bounded wait keeps the same worker",async()=>{
  const {make,ctx,emit,calls}=fixture()
  const pool=make()
  const [{id}]=await pool.execute("start",args,ctx)
  const waiting=pool.waitForChange()
  emit({type:"tool_execution_start",toolName:"bootgear_question"})
  await waiting
  assert.equal((await pool.execute("wait",{id,seconds:0.01},ctx))[0].status,"waiting")
  emit({type:"tool_execution_end",toolName:"bootgear_question"})
  assert.equal(pool.active()[0].status,"running")
  await pool.shutdown()
  assert.equal(calls.at(-1),"dispose")
  const next=make()
  next.restore(ctx)
  assert.equal((await next.execute("status",{id},ctx))[0].status,"aborted")
})
test("assistant errors cannot pass as completed work",async()=>{
  const {make,ctx,emit,idle}=fixture()
  const pool=make()
  const [{id}]=await pool.execute("start",args,ctx)
  emit({type:"message_end",message:{role:"assistant",stopReason:"error",errorMessage:"No credentials"}})
  idle.resolve()
  const [row]=await pool.execute("wait",{id},ctx)
  assert.equal(row.status,"failed")
  assert.match(row.error,/No credentials/)
})
test("an idle session cannot complete pending role work",async()=>{
  const {make,ctx,idle,deny}=fixture()
  deny()
  const pool=make()
  const [{id}]=await pool.execute("start",args,ctx)
  idle.resolve()
  assert.equal((await pool.execute("wait",{id},ctx))[0].status,"idle")
  assert.equal(pool.active().length,1)
})
test("failures stay visible and copied parent entries grant no handle",async()=>{
  const {make,ctx,session}=fixture()
  session.prompt=async()=>{throw Error("No credentials")}
  const pool=make()
  const [{id}]=await pool.execute("start",args,ctx)
  const [failure]=await pool.execute("wait",{id},ctx)
  assert.equal(failure.status,"failed")
  assert.match(failure.error,/credentials/)
  ctx.sessionManager.getSessionId=()=>"fork"
  const next=make()
  next.restore(ctx)
  await assert.rejects(next.execute("resume",{id,task:"retry"},ctx),/Unknown/)
})

test("a one-worker limit covers concurrent opens and frees the slot after settlement",async()=>{
  const {make,ctx,idle}=fixture()
  const pool=make({maxWorkers:1})
  const start=pool.execute("start",args,ctx)
  await assert.rejects(pool.execute("start",args,ctx),/worker limit/)
  const [{id}]=await start
  idle.resolve()
  await pool.execute("wait",{id},ctx)
  await pool.execute("followup",{id,task:"next"},ctx)
  await pool.shutdown()
})

test("completion reports the role and result to the parent and asks for coordination",async()=>{
  const {make,ctx,idle,messages}=fixture()
  const pool=make()
  const [{id}]=await pool.execute("start",args,ctx)
  assert.equal((await pool.execute("wait",{id,seconds:0.01},ctx))[0].status,"running")
  const settled=pool.waitForChange()
  idle.resolve()
  await settled
  const {message,options}=messages.at(-1)
  assert.match(message.content,/finder.*completed.*coordination.*done/s)
  assert.equal(options.triggerTurn,true)
})

test("waiting parent gets the worker result once, without a second model turn", async()=>{
  const {make,ctx,idle,messages}=fixture()
  const pool=make()
  const [{id}]=await pool.execute("start",args,ctx)
  const wait=pool.execute("wait",{id},ctx)
  idle.resolve()
  assert.equal((await wait)[0].result,"done")
  assert.equal(messages.length,0)
})

test("a session limit survives restore and cannot exceed the configured maximum", async()=>{
  const {make,ctx}=fixture()
  const pool=make({maxWorkers:3})
  await pool.execute("limit",{count:1},ctx)
  const resumed=make({maxWorkers:3})
  resumed.restore(ctx)
  await resumed.execute("start",args,ctx)
  await assert.rejects(resumed.execute("start",args,ctx),/worker limit/)
  await assert.rejects(resumed.execute("limit",{count:4},ctx),/maximum/)
  await resumed.shutdown()
})

test("late review completion includes findings before the closing summary", async()=>{
  const {make,ctx,idle,session,messages}=fixture()
  session.getLastAssistantText=()=>"Must fix the first issue."+"x".repeat(5000)+"Summary."
  const pool=make()
  await pool.execute("start",args,ctx)
  const settled=pool.waitForChange()
  idle.resolve()
  await settled
  assert.match(messages[0].message.content,/Must fix.*Summary/)
})

for (const mode of ["explicit wait", "settlement"]) {
  test(`steering during ${mode} leaves the worker running`, async()=>{
    const {make,ctx,idle,messages}=fixture()
    let queued=false
    ctx.hasPendingMessages=()=>queued
    const pool=make()
    const [{id}]=await pool.execute("start",args,ctx)
    const controller=new AbortController()
    const wait=mode==="explicit wait"
      ? pool.execute("wait",{id,seconds:300},ctx,controller.signal)
      : pool.waitForChange(controller.signal,ctx)
    queued=true
    const timer=setTimeout(()=>controller.abort(new Error("steering was blocked")),1000)
    try {
      const result=await wait
      assert.equal(controller.signal.aborted,false)
      if (mode==="explicit wait") assert.equal(result[0].status,"running")
      assert.equal(pool.active()[0].status,"running")
      const done=pool.waitForChange()
      idle.resolve()
      await done
      assert.equal(messages.length,1)
    } finally {
      clearTimeout(timer)
      await pool.shutdown()
    }
  })
}

test("the worker status shows live roles, questions and completion", async()=>{
  const {make,ctx,idle,emit}=fixture()
  const statuses=[]
  ctx.ui={setStatus:(key,text)=>statuses.push([key,text])}
  const pool=make()
  const [{id}]=await pool.execute("start",args,ctx)
  assert.match(statuses.at(-1)?.[1] ?? "",/finder running/)
  emit({type:"tool_execution_start",toolName:"bootgear_question"})
  assert.match(statuses.at(-1)[1],/finder waiting/)
  emit({type:"tool_execution_end",toolName:"bootgear_question"})
  idle.resolve()
  await pool.execute("wait",{id},ctx)
  assert.deepEqual(statuses.at(-1),["bootgear-workers",undefined])
})

async function savedWorker(){
  const worker=fixture()
  const {make,ctx,idle}=worker
  const first=make()
  const [{id}]=await first.execute("start",args,ctx)
  idle.resolve()
  await first.execute("wait",{id},ctx)
  await first.shutdown()
  return {...worker,id}
}

test("a wait issued alongside resume observes the new turn, never the saved completion", async()=>{
  const {make,ctx,id,session}=await savedWorker()
  const restored=make()
  restored.restore(ctx)
  const reopened=Promise.withResolvers()
  session.waitForIdle=()=>reopened.promise
  session.getLastAssistantText=()=>"new result"
  const resume=restored.execute("resume",{id,task:"new task"},ctx)
  const wait=restored.execute("wait",{id},ctx)
  await resume
  reopened.resolve()
  const [row]=await wait
  assert.equal(row.status,"completed")
  assert.equal(row.result,"new result")
  await restored.shutdown()
})

test("a timed wait during reopen reports running and a failed reopen publishes the error", async()=>{
  const {ctx,id}=await savedWorker()
  const opening=Promise.withResolvers()
  const restored=workerPool({appendEntry(){},sendMessage(){}},{maxWorkers:2,open:()=>opening.promise})
  restored.restore(ctx)
  await restored.execute("resume",{id,task:"retry"},ctx)
  const [waiting]=await restored.execute("wait",{id,seconds:0.01},ctx)
  assert.equal(waiting.status,"running")
  await assert.rejects(restored.execute("resume",{id,task:"duplicate"},ctx),/resuming/)
  const wait=restored.execute("wait",{id},ctx)
  opening.reject(Error("Missing worker session file"))
  const [failed]=await wait
  assert.equal(failed.status,"failed")
  assert.match(failed.error,/Missing worker session file/)
  await restored.shutdown()
})

test("aborting during resume does not prompt the reopened worker",async()=>{
  const {ctx,id,session,calls}=await savedWorker()
  const opening=Promise.withResolvers()
  const restored=workerPool({appendEntry(){},sendMessage(){}},{maxWorkers:1,open:()=>opening.promise})
  restored.restore(ctx)
  await restored.execute("resume",{id,task:"cancel me"},ctx)
  const abort=restored.execute("abort",{id},ctx)
  opening.resolve(session)
  assert.equal((await abort)[0].status,"aborted")
  assert.ok(!calls.includes("cancel me"))
  await restored.shutdown()
})

test("completed reports remain available through worker status after reload",async()=>{
  const {make,ctx,idle}=fixture()
  const pool=make()
  const [{id}]=await pool.execute("start",args,ctx)
  idle.resolve()
  await pool.execute("wait",{id},ctx)
  await pool.shutdown()
  const restored=make()
  restored.restore(ctx)
  assert.equal((await restored.execute("status",{id},ctx))[0].result,"done")
})
