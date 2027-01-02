import { fileURLToPath } from "node:url";
import { resolve } from "node:path";
import { createBashToolDefinition, createLocalBashOperations, getAgentDir, DefaultPackageManager,
  SettingsManager, getPackageDir, loadSkills, parseArgs, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { canonical, selectedInventory } from "./selection.mjs";
import { contextEnvironment, mergeDecisions, askQuestion, runGear, gearArgs } from "./runtime.mjs";
import { notice, registerContext } from "./advisories.mjs";
import { coordinationDriver, pollInbox } from "./coordination.mjs";
import { registerWorkers } from "./workers.ts";
import { verifyViews } from "../../../pi/generate-views.mjs";

const root=resolve(fileURLToPath(new URL("../../../",import.meta.url)));
const gear=resolve(root,"plugins/cli/bin/gear");
const parents=new Map<string,{pi:ExtensionAPI,ctx:any}>();
const questions=new Map<string,{worker:string,parent:string,question:string,options:string[],accept:(answer:string)=>void,reject:(error:Error)=>void}>();
const questionSchema=Type.Object({question:Type.String(),options:Type.Array(Type.String(),{minItems:1})});
const result=(value:unknown)=>({content:[{type:"text" as const,text:JSON.stringify(value)}],details:value});

export function installBridge(pi:ExtensionAPI, options:any={}) {
  const agentDir=getAgentDir();
  const binding=options.binding;
  // Pi reads skill descriptions after loading extensions, before session_start.
  let catalog:any=options.catalog, refreshError="";
  if(!binding) {
    try {
      if(process.versions.bun){
        // The standalone Pi executable cannot run the Node view writer.
        const child=spawnSync("node",["pi/generate-views.mjs","--startup"],{cwd:root,encoding:"utf8"});
        if(child.error) throw child.error;
        if(child.status!==0) throw Error(child.stderr.trim()||"Pi view verification failed.");
        catalog=JSON.parse(child.stdout);
      }else catalog=verifyViews(root,{repair:true});
    }
    catch(error) { refreshError=String(error)+". Check the Pi files and write access. Use a writable checkout and run /reload."; }
  }
  let paths:string[]=options.paths??[];
  let instance="inactive";
  const aliases=new Set(Object.values(catalog?.plugins??{}).flatMap((plugin:any)=>Object.keys(plugin.skills)));
  const generated=resolve(root,"pi/generated")+"/";
  const unavailable=(name:string,path?:string)=>{
    const file=canonical(path);
    const owned=aliases.has(name)||file?.startsWith(generated)||path?.startsWith(generated);
    return owned&&!paths.includes(file);
  };
  let inventory=options.inventory;
  let skillPaths:string[]=[];
  if(!binding) pi.on("resources_discover",()=>({skillPaths}));
  let ready=false, failure="", startupContext:string[]=[], turn=0, continued=false;
  let manager:any;
  let latestCtx:any;
  const env=(ctx:any)=>({...contextEnvironment(ctx,agentDir,binding),BOOTGEAR_PI_INSTANCE:instance});
  const payload=(ctx:any,event:any)=>({session_id:ctx.sessionManager.getSessionId(),cwd:ctx.cwd,
    turn_id:`turn-${turn}`,tool_use_id:event.toolCallId ?? `event-${turn}`,tool_input:event.input ?? {},
    ...(binding?{agent_id:binding.participant,agent_type:binding.role}:{}),...event});
  const call=(ctx:any,operation:string,event:any,signal?:AbortSignal)=>runGear(gear,["cli","pi-context",operation],payload(ctx,event),env(ctx),signal);
  const notify=(ctx:any,text:string)=>{ctx.ui.notify(`Bootgear: ${text}`,"error");};
  const pendingQuestions=(worker?:string)=>Array.from(questions.entries()).flatMap(([question_id,item])=>
    item.parent===latestCtx?.sessionManager.getSessionId() && (!worker||item.worker===worker)
      ? [{question_id,worker:item.worker,question:item.question,options:item.options}] : []);
  const context=(texts:string[])=>{
    if(texts.length) pi.sendMessage(notice("bootgear",texts.join("\n\n")),{triggerTurn:false});
  };
  const inbox=pollInbox();
  let driver:ReturnType<typeof coordinationDriver> | undefined;
  const event=async(ctx:any,value:any)=>{
    if(!ready) throw new Error(failure || "Bootgear Pi setup is incomplete. Run cli:setup.");
    const response:any=await call(ctx,"event",value);
    if(response.coordination) {
      inbox.sync(response.coordination);
      driver?.sync(response.coordination);
    }
    return mergeDecisions(response);
  };
  const stopFailure=(ctx:any,error:unknown)=>{
    const text=error instanceof Error?error.message:String(error);
    failure=text;ctx.abort();notify(ctx,text);context([text]);return text;
  };
  const obligations=async(ctx:any,participant:string)=>{
    const value:any=await call(ctx,"obligations",{participant});
    return value.can_complete === true;
  };

  pi.on("session_start",async(start,ctx)=>{
    latestCtx=ctx;ready=false;failure="";startupContext=[];skillPaths=[];
    instance=randomUUID();
    let project=false;
    try{
      if(!binding){
        await driver?.shutdown();
        driver=undefined;
        inbox.sync({poll:false});
        paths=[];
        if(refreshError) throw Error(refreshError);
        const choice=await selectedInventory({DefaultPackageManager,SettingsManager,getPackageDir,loadSkills,parseArgs},
          root,catalog,pi,ctx,agentDir);
        ({inventory,paths,project}=choice);
        skillPaths=choice.missing;
        for(const message of choice.notices) notify(ctx,message);
        if(choice.advice) ctx.ui.notify("Bootgear: "+choice.advice,"info");
        const sessionEnv={...env(ctx),BOOTGEAR_PI_LISTENER:"1"};
        driver=coordinationDriver(
          (args:string[],signal:AbortSignal)=>runGear(gear,["--json","cli","coordination",...args],{},sessionEnv,signal,
            args[0]==="heartbeat"?6200000:330000),
          inbox.put,
          (error:unknown)=>{notify(ctx,String(error));context(["Coordination failed: "+String(error)]);});
      }
      await call(ctx,"inventory",{session_file:ctx.sessionManager.getSessionFile(),header:ctx.sessionManager.getHeader(),inventory});
      if(!inventory.plugins.length) return;
      ready=true;
      const source=({reload:"startup",new:"clear"} as any)[start.reason] ?? start.reason;
      startupContext.push(...(await event(ctx,{hook_event_name:"SessionStart",source})).context);
      if(!binding){parents.set(ctx.sessionManager.getSessionId(),{pi,ctx});manager?.restore(ctx);}
    }catch(error){
      failure=error instanceof Error?error.message:String(error);
      if(!ready){
        paths=[];skillPaths=[];instance="inactive";
        if(/Shared runtime is (missing|not ready)|Managed Python is unavailable/.test(failure)){
          const quote=(value:string)=>"'"+value.replaceAll("'","'\"'\"'")+"'";
          const command=(project?"cd "+quote(ctx.cwd)+" && ":"")+"PI_CODING_AGENT_DIR="+quote(agentDir)+" "+
            quote(gear)+" --host pi cli setup --operation repair"+(project?" --pi-project":"");
          failure="The prepared Python runtime does not match this package. Run this command, then /reload in Pi.\n"+command;
        }
      }
      notify(ctx,failure);
      if(ready) startupContext.push(failure);
    }
  });
  pi.on("before_agent_start",async(start,ctx)=>{
    const prompt=start.systemPromptOptions;
    if(prompt) {
      prompt.skills=prompt.skills.filter(skill=>!unavailable(skill.name,skill.filePath));
      prompt.promptGuidelines.push("Bootgear context is advisory. It contains no new user request.");
      if(ready && !binding) prompt.promptGuidelines.push("Use bootgear_worker_status to recover worker reports and questions.");
    }
    latestCtx=ctx;
    const update=inbox.take();
    if(update) startupContext.push(update);
    const content=startupContext.splice(0).join("\n\n");
    if(content) return {message:notice("bootgear-recall",content)};
  });
  registerContext(pi,inbox);
  pi.on("input",async(input,ctx)=>{
    const alias=input.text.match(/^\/skill:([^ ]+)/)?.[1];
    const command=alias && pi.getCommands().find(item=>item.source==="skill"&&item.name==="skill:"+alias);
    if(alias && unavailable(alias,command ? command.sourceInfo?.path : undefined)){
      notify(ctx,failure || "This skill is inactive. Check pi config and run /reload.");
      return {action:"handled"};
    }
    continued=false;
    // Send recall before Pi appends the task. Custom triggers skip input.
    const content=startupContext.splice(0).join("\n\n");
    if(content) pi.sendMessage(notice("bootgear-recall",content),{triggerTurn:false});
    if(ready){try{context((await event(ctx,{hook_event_name:"UserPromptSubmit",prompt:input.text})).context);}
      catch(error){stopFailure(ctx,error);return {action:"handled"};}}
  });
  pi.on("turn_start",()=>{turn++;});
  pi.registerTool(createBashToolDefinition(process.cwd(),{spawnHook:(spawn)=>{
    if(!latestCtx) throw new Error("Pi session context is unavailable");
    return {...spawn,env:{...spawn.env,...env(latestCtx)}};
  }}));
  pi.on("user_bash",async(_input,ctx)=>{
    latestCtx=ctx;
    const operations=createLocalBashOperations();
    return {operations:{exec:(command,cwd,settings)=>operations.exec(command,cwd,
      {...settings,env:{...settings.env,...env(ctx)}})}};
  });
  pi.on("tool_call",async(tool,ctx)=>{
    latestCtx=ctx;
    if(binding?.readOnly && ["write","edit","bash"].includes(tool.toolName))
      return {block:true,reason:"This role can read the artifact and write only assigned workflow records."};
    if(tool.toolName==="read" && typeof tool.input.path==="string"){
      const file=canonical(resolve(ctx.cwd,tool.input.path));
      if(file?.startsWith(generated)&&!paths.some(path=>
          file.startsWith(resolve(path,"..")+"/")||file.startsWith(resolve(path,"../../../references")+"/")))
        return {block:true,reason:failure||"This Bootgear plugin is inactive."};
    }
    if(!ready) return tool.toolName.startsWith("bootgear_")?
      {block:true,reason:failure||"Bootgear is inactive. Check pi config and run /reload."}:undefined;
    try{
      const decision=await event(ctx,{hook_event_name:"PreToolUse",tool_name:tool.toolName === "bash"?"Bash":tool.toolName,
        tool_use_id:tool.toolCallId,tool_input:tool.input});
      context(decision.context);
      if(decision.updatedInput) Object.assign(tool.input,decision.updatedInput);
      if(decision.deny) return {block:true,reason:decision.deny};
    }catch(error){return {block:true,reason:stopFailure(ctx,error)};}
  });
  pi.on("tool_result",async(tool,ctx)=>{
    if(!ready) return;
    try{
      const response=tool.toolName === "bootgear_worker_status" ? tool.details :
        {content:tool.content,details:tool.details};
      context((await event(ctx,{hook_event_name:"PostToolUse",tool_name:tool.toolName === "bash"?"Bash":tool.toolName,
        tool_use_id:tool.toolCallId,tool_input:tool.input,tool_response:response})).context);
    }catch(error){stopFailure(ctx,error);}
  });
  pi.on("session_before_compact",async(compact,ctx)=>{
    if(!ready) return;
    try{await event(ctx,{hook_event_name:"PreCompact",trigger:compact.reason === "manual"?"manual":"auto"});}
    catch(error){stopFailure(ctx,error);return {cancel:true};}
  });
  pi.on("session_compact",async(compact,ctx)=>{
    if(!ready) return;
    try{
      await event(ctx,{hook_event_name:"PostCompact",trigger:compact.reason === "manual"?"manual":"auto"});
      startupContext.push(...(await event(ctx,{hook_event_name:"SessionStart",source:"compact"})).context);
      const pending=pendingQuestions();
      if(pending.length) startupContext.push("Pending worker questions. "+JSON.stringify(pending));
      context(startupContext.splice(0));
    }catch(error){stopFailure(ctx,error);}
  });
  pi.on("agent_before_settle",async(boundary,ctx)=>{
    if(boundary.outcome === "aborted" || ctx.signal?.aborted) return;
    if(!ready) return;
    try{
      while(manager?.active().length && manager.active().every((row:any)=>row.status === "running")){
        await manager.waitForChange(ctx.signal,ctx);
        if(ctx.signal?.aborted || ctx.hasPendingMessages()) return;
      }
      const decision=await event(ctx,{hook_event_name:"Stop",stop_hook_active:continued});
      const update=inbox.take();
      if(update) {
        decision.context.push(update);
        decision.continue=true;
      }
      const active=manager?.active() ?? [];
      if(active.length){
        decision.context.push(`Required workers need attention: ${JSON.stringify(active)}. Answer, resume, or reassign their work.`);
        decision.continue=true;
      }
      if(decision.continue) continued=true;
      const entries=decision.context.length?[{type:"custom_message" as const,...notice("bootgear-stop",decision.context.join("\n\n"))}]:[];
      return {entries:[...boundary.entries,...entries],continue:boundary.continue || decision.continue};
    }catch(error){stopFailure(ctx,error);}
  });
  pi.registerTool({name:"bootgear_question",label:"Bootgear question",description:"Ask one permitted work question. Options use simple text.",
    parameters:questionSchema,async execute(id,params,signal,_update,ctx){
      if(binding){
        const questionId=`${ctx.sessionManager.getSessionId()}:${id}`;
        const parent=parents.get(binding.parentSessionId);
        if(!parent) throw new Error("Pi worker parent is unavailable for questions");
        const answer=new Promise<string>((accept,reject)=>{
          questions.set(questionId,{...params,worker:binding.participant,parent:binding.parentSessionId,accept,reject});
          signal?.addEventListener("abort",()=>{questions.delete(questionId);reject(new Error("Worker question cancelled"));},{once:true});
        });
        try{
          await runGear(gear,["--json","cli","coordination","send","main",JSON.stringify({kind:"question",question_id:questionId,worker:binding.participant,...params})],{},env(ctx),signal);
          parent.pi.sendMessage(notice("bootgear-worker-question",JSON.stringify({question_id:questionId,worker:binding.participant,...params}),true),
            {deliverAs:"followUp",triggerTurn:true});
          return result({question_id:questionId,answer:await answer});
        }finally{questions.delete(questionId);}
      }
      return result(await askQuestion(ctx,params,signal));
    }});
  pi.registerTool({name:"bootgear_gear",label:"Bootgear command",description:"Run Gear with provider and command first, e.g. [\"cli\",\"coordination\",\"poll\"]. Host and seat are automatic.",
    parameters:Type.Object({argv:Type.Array(Type.String(),{minItems:2}),input:Type.Optional(Type.Record(Type.String(),Type.Unknown()))}),async execute(_id,params,signal,_update,ctx){
      const argv=gearArgs(params.argv,binding?.readOnly,gear);
      return result(await runGear(gear,["--json",...argv],params.input ?? {},env(ctx),signal));
    }});
  if(!binding){
    pi.registerTool({name:"bootgear_worker_answer",label:"Answer worker",description:"Answer a waiting worker question by its original identity.",
      parameters:Type.Object({worker:Type.String(),question_id:Type.String(),answer:Type.String()}),
      async execute(_id,params,_signal,_update,ctx){
        const pending=questions.get(params.question_id);
        if(!pending || pending.worker !== params.worker || pending.parent !== ctx.sessionManager.getSessionId())
          throw new Error("Worker question is missing or belongs to another participant");
        await obligations(ctx,params.worker);
        if(questions.get(params.question_id)!==pending)
          throw new Error("Worker question is no longer pending");
        pending.accept(params.answer);questions.delete(params.question_id);return result({status:"answered"});
      }});
    manager=registerWorkers(pi,{agentDir,pendingQuestions,
      skillPaths:()=>paths,
      bridge:(workerPi,binding)=>installBridge(workerPi,{binding,inventory,paths,catalog}),
      canComplete:async(ctx,row)=>obligations(ctx,row.sessionId),
      onStatus:async(ctx,rows)=>{if(ready) await event(ctx,{hook_event_name:"NativeStatus",tool_response:{workers:rows}});}});
    pi.on("session_shutdown",async(_shutdown,ctx)=>{
      parents.delete(ctx.sessionManager.getSessionId());
      for(const [id,item] of questions){if(item.parent === ctx.sessionManager.getSessionId()){item.reject(new Error("Parent session shut down"));questions.delete(id);}}
      await driver?.shutdown();
      driver=undefined;
      inbox.sync({poll:false});
      await manager.shutdown();
      ctx.ui.setStatus("bootgear-workers",undefined);
    });
  }
}

export default function(pi:ExtensionAPI){installBridge(pi);}
