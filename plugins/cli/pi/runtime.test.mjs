import test from "node:test";
import assert from "node:assert/strict";
import { contextEnvironment, mergeDecisions, selectedInventory, askQuestion } from "./runtime.mjs";

test("each shell call takes the active session and profile", () => {
  const ctx = {cwd:"/project",sessionManager:{getSessionId:()=>"active",getSessionFile:()=>"/session"}};
  const env = contextEnvironment(ctx,"/profile",{rootSessionId:"root",participant:"worker"});
  assert.equal(env.BOOTGEAR_HOST,"pi");
  assert.equal(env.BOOTGEAR_SESSION_ID,"active");
  assert.equal(env.PI_CODING_AGENT_DIR,"/profile");
  assert.equal(env.BOOTGEAR_COORDINATION_ROOT_SESSION_ID,"root");
  assert.equal(env.BOOTGEAR_COORDINATION_PARTICIPANT,"worker");
});

test("native decisions preserve context and refuse malformed controls", () => {
  assert.deepEqual(mergeDecisions({decisions:[{kind:"observe"}]}),{context:[],continue:false});
  assert.deepEqual(mergeDecisions({decisions:[{kind:"add_context",content:"recall"},{kind:"continue",reason:"work"}]}),
                   {context:["recall","work"],continue:true});
  assert.throws(()=>mergeDecisions({decisions:[{kind:"unknown"}]}),/decision/);
});

test("provider selection checks loaded command paths and dependency closure", () => {
  const catalog={plugins:{cli:{root:"plugins/cli",version:"1",dependencies:[],skills:{"bootgear-cli-gear":"pi/generated/cli/SKILL.md"}},
                         advisor:{root:"plugins/advisor",version:"1",dependencies:["cli"],skills:{"bootgear-advisor-advisor":"pi/generated/advisor/SKILL.md"}}}};
  const loaded=[{name:"skill:bootgear-cli-gear",source:"skill",sourceInfo:{path:"/root/pi/generated/cli/SKILL.md"}}];
  assert.deepEqual(selectedInventory("/root",catalog,loaded).plugins.map(item=>item.name),["cli"]);
  assert.throws(()=>selectedInventory("/root",catalog,[{name:"skill:bootgear-advisor-advisor",source:"skill",sourceInfo:{path:"/root/pi/generated/advisor/SKILL.md"}}]),/dependency/);
});

test("questions use select and input in TUI and RPC and refuse unavailable UI", async () => {
  const calls=[];
  const ctx={hasUI:true,mode:"rpc",ui:{select:async(title,options)=>{calls.push(options);return "Custom answer";},input:async()=>"answer"}};
  const result=await askQuestion(ctx,{question:"Choose",options:["One","Two"]});
  assert.equal(result.answer,"answer");
  assert.equal(calls.length,1);
  await assert.rejects(askQuestion({...ctx,hasUI:false},{question:"Choose",options:["One"]}),/unavailable/);
});

test("normalize Gear display commands before enforcing worker permissions",async()=>{
  const {gearArgs}=await import("./runtime.mjs")
  const route=["cli","coordination","poll"]
  assert.deepEqual(gearArgs(["gear","--host","pi",...route],true,"/pkg/gear"),route)
  assert.deepEqual(gearArgs(["/pkg/gear","--host","pi",...route],true,"/pkg/gear"),route)
  assert.deepEqual(gearArgs(route,true,"/pkg/gear"),route)
  assert.throws(()=>gearArgs(["gear","--host","pi","cli","setup"],true,"/pkg/gear"))
  assert.throws(()=>gearArgs(["--host","codex",...route],false,"/pkg/gear"))
  const reading=["engine","task","reading","record","parent-run","--input","-"]
  assert.deepEqual(gearArgs(reading,true,"/pkg/gear"),reading)
  for (const command of ["compare","status"])
    assert.throws(()=>gearArgs(["engine","task","reading",command],true,"/pkg/gear"))
  assert.throws(()=>gearArgs(["engine","task","state","transition"],true,"/pkg/gear"))
})

test("tool reminders cannot replace a worker task or disturb tool call pairs",async()=>{
  const {orderContext}=await import("./runtime.mjs")
  const task={role:"user",content:"poll"}
  const reminder={role:"custom",customType:"bootgear",content:"review ledger"}
  const pair=[{role:"assistant"},{role:"toolResult"}]
  assert.deepEqual(orderContext([task,...pair,reminder,reminder]),[reminder,task,...pair])
})

test("coordination has one main poll and an independent heartbeat until shutdown",async()=>{
  const {coordinationDriver}=await import("./coordination.mjs")
  const calls=[],reports=[]
  const driver=coordinationDriver(async (args,signal)=>{
    calls.push(args)
    if(calls.length===2) return {status:"idle"}
    return new Promise(resolve=>signal.addEventListener("abort",resolve,{once:true}))
  },report=>reports.push(report),assert.fail)
  driver.sync({heartbeat:true,poll:true})
  driver.sync({heartbeat:true,poll:true})
  await new Promise(resolve=>setImmediate(resolve))
  assert.deepEqual(calls,[["heartbeat","--wait","6180"],["poll","--wait","300"],["poll","--wait","300"]])
  await driver.shutdown()
  assert.deepEqual(reports,[])
})

test("a finished review does not restart the waiting poll",async()=>{
  const {coordinationDriver}=await import("./coordination.mjs")
  let calls=0
  const driver=coordinationDriver(async()=>++calls===1 ? {status:"idle",wait:false} : {status:"stopped"},assert.fail,assert.fail)
  driver.sync({poll:true})
  await new Promise(resolve=>setImmediate(resolve))
  await driver.shutdown()
  assert.equal(calls,1)
})

test("coordination ignores elapsed drift and reports a replaced owner",async()=>{
  const {coordinationDriver}=await import("./coordination.mjs")
  const reports=[]
  const row={seat:"finder",identity:{participant:"first"},subjects:["read caller"],recovery:"resume first"}
  const values=[{status:"blocked",blocked:[{...row,last_poll_age:1}]},
    {status:"blocked",blocked:[{...row,last_poll_age:2}]},
    {status:"blocked",blocked:[{...row,identity:{participant:"second"},recovery:"resume second"}]}]
  let done
  const received=new Promise(resolve=>{done=resolve})
  const driver=coordinationDriver(async(_args,signal)=>values.shift() ??
    new Promise(resolve=>signal.addEventListener("abort",resolve,{once:true})),value=>{
    reports.push(value);if(reports.length===2)done()
  },assert.fail)
  driver.sync({poll:true})
  let timer
  try {
    await Promise.race([received,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error("owner update missing")),4000)})])
    assert.deepEqual(reports.map(value=>value.blocked[0].identity.participant),["first","second"])
  } finally {clearTimeout(timer);await driver.shutdown()}
})

test("a growing unread batch replaces earlier deliveries and keeps other work",async()=>{
  const {pollInbox}=await import("./coordination.mjs")
  const inbox=pollInbox()
  const first={kind:"message",message_id:"m1",message:"first"}
  inbox.put({kind:"assignment",message_id:"m3",assignment_id:"a1"})
  inbox.put({status:"blocked"})
  inbox.put(first)
  inbox.put({kind:"messages",message_id:"m1,m2",messages:[first,{message_id:"m2",message:"second"}]})
  const update=inbox.take()
  assert.equal(update.match(/"first"/g).length,1)
  for (const value of ["second","a1","blocked","m1,m2"]) assert.ok(update.includes(value))
})

for (const [name, pending, state, retained] of [
  ["acknowledged", {message_id:"m1"}, {poll:false}, false],
  ["refreshed", {message_id:"m1"}, {poll:true,unread:["m1"]}, true],
  ["batch refreshed", {message_id:"m1,m2"}, {poll:true,unread:["m1","m2"]}, true],
  ["batch partly acknowledged", {message_id:"m1,m2"}, {poll:true,unread:["m2"]}, true],
  ["batch acknowledged", {message_id:"m1,m2"}, {poll:true,unread:["m3"]}, false],
  ["completed", {status:"done"}, {poll:false,unread:[]}, false],
  ["reopened", {status:"done"}, {poll:true,unread:[]}, false],
]) {
  test(`queued poll after ${name}`,async()=>{
    const {pollInbox}=await import("./coordination.mjs")
    const inbox=pollInbox()
    inbox.put(pending)
    inbox.sync(state)
    if (retained) {
      inbox.put({status:"blocked"})
      assert.match(inbox.take(),/m1/)
    } else {
      assert.equal(inbox.take(),undefined)
    }
    inbox.put({message_id:"m2",message:"new"})
    assert.match(inbox.take(),/m2/)
    assert.equal(inbox.take(),undefined)
  })
}

test("a worker can read Gear help even when the help command writes plain text",async()=>{
  const {runGear}=await import("./runtime.mjs")
  const help=await runGear("/bin/echo",["--json","cli","coordination","join","--help"],{},
    {GEAR_CALLER_CWD:process.cwd()})
  assert.match(help.text,/join --help/)
  await assert.rejects(runGear("/bin/echo",["--json","cli","coordination","poll"],{},
    {GEAR_CALLER_CWD:process.cwd()}),/malformed/)
})

test("terminal poll reports once and stops its listener",async()=>{
  const {coordinationDriver}=await import("./coordination.mjs")
  const calls=[],reports=[]
  const driver=coordinationDriver(async(args,signal)=>{
    calls.push(args[0])
    if(args[0]==="poll") return {status:"done"}
    return new Promise(resolve=>signal.addEventListener("abort",resolve,{once:true}))
  },value=>reports.push(value),assert.fail)
  driver.sync({heartbeat:true,poll:true})
  await new Promise(resolve=>setImmediate(resolve))
  assert.deepEqual(calls,["heartbeat","poll"])
  assert.deepEqual(reports,[{status:"done"}])
  driver.sync({heartbeat:true,poll:false})
  driver.sync({heartbeat:true,poll:true})
  await new Promise(resolve=>setImmediate(resolve))
  assert.deepEqual(calls,["heartbeat","poll","poll"])
  await driver.shutdown()
})
