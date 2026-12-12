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
