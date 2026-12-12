import test from "node:test"
import assert from "node:assert/strict"
import { workerPool } from "./pool.mjs"

function fixture() {
  const entries = []
  const ctx = {sessionManager:{getSessionId:()=>"parent",getBranch:()=>entries}}
  const idle = Promise.withResolvers()
  const calls = []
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
  const pi = {appendEntry:(customType,data)=>entries.push({type:"custom",customType,data}),sendMessage(){}}
  let allowed=true
  const make=()=>workerPool(pi,{open:async()=>session,canComplete:async()=>allowed})
  return {make,ctx,idle,calls,session,emit:value=>event(value),deny:()=>allowed=false}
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
