import { spawn } from "node:child_process";
import { resolve } from "node:path";

export function contextEnvironment(ctx, agentDir, binding) {
  const id = ctx.sessionManager.getSessionId();
  if (!id || !/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(id)) throw new Error("Pi session identity is missing or unsafe");
  if (binding?.sessionId && binding.sessionId !== id) throw new Error("Pi worker binding has another session ID");
  const env = {...process.env, BOOTGEAR_HOST:"pi", BOOTGEAR_SESSION_ID:id, PI_SESSION_ID:id,
    PI_CODING_AGENT_DIR:agentDir, GEAR_CALLER_CWD:ctx.cwd,
    BOOTGEAR_COORDINATION_ROOT_SESSION_ID:binding?.rootSessionId ?? id,
    BOOTGEAR_COORDINATION_PARTICIPANT:binding?.participant ?? ":host"};
  delete env.PI_SESSION_FILE;
  const file = ctx.sessionManager.getSessionFile();
  if (file) env.PI_SESSION_FILE = file;
  return env;
}

export function selectedInventory(root, catalog, commands) {
  const plugins=[];
  const loaded = new Map(commands.filter(item=>item.source === "skill").map(item=>[item.name,item]));
  for (const [name, plugin] of Object.entries(catalog.plugins)) {
    const skills=Object.entries(plugin.skills);
    const selected=skills.filter(([skill])=>loaded.has(`skill:${skill}`));
    if (!selected.length) continue;
    const problems=[];
    for (const [skill,path] of skills) {
      const source=loaded.get(`skill:${skill}`)?.sourceInfo?.path;
      if (!source || resolve(source) !== resolve(root,path)) problems.push(skill);
    }
    if (problems.length) throw new Error(`Pi skills are missing or shadowed: ${problems.join(", ")}. Reload Pi.`);
    plugins.push({name,root:resolve(root,plugin.root),version:plugin.version,enabled:true});
  }
  const names=new Set(plugins.map(plugin=>plugin.name));
  for (const plugin of plugins) {
    for (const dependency of catalog.plugins[plugin.name].dependencies) {
      if (!names.has(dependency)) throw new Error(`Pi plugin ${plugin.name} needs dependency ${dependency}. Run cli:setup.`);
    }
  }
  return {plugins,source:root,scope:"session"};
}

export function mergeDecisions(value) {
  if (!value || !Array.isArray(value.decisions)) throw new Error("Pi event has no decisions");
  /** @type {{ context: string[], continue: boolean, deny?: string, updatedInput?: Record<string,unknown> }} */
  const result={context:[],continue:false};
  for (const item of value.decisions) {
    if (!item || !["observe","add_context","deny","continue"].includes(item.kind)) throw new Error("Invalid Pi provider decision");
    if (item.kind !== "observe") {
      const text=item.content ?? item.reason;
      if (typeof text !== "string" || !text) throw new Error("Pi provider decision needs text");
      if (item.kind === "deny") result.deny=text;
      else result.context.push(text);
      if (item.kind === "continue") result.continue=true;
    }
    if (item.updatedInput) result.updatedInput=item.updatedInput;
  }
  return result;
}

export async function askQuestion(ctx, params, signal) {
  if (!ctx.hasUI || !["tui","rpc"].includes(ctx.mode)) throw new Error("Pi question UI is unavailable in this mode");
  if (signal?.aborted) return {cancelled:true,answer:null};
  const options=[...params.options,"Custom answer"];
  const selection=await ctx.ui.select(params.question,options,{signal});
  if (selection === undefined) return {cancelled:true,answer:null};
  const answer=selection === "Custom answer" ? await ctx.ui.input(params.question,undefined,{signal}) : selection;
  return {cancelled:answer === undefined,answer:answer ?? null};
}

export function runGear(executable, args, payload, env, signal) {
  return new Promise((accept,reject)=>{
    const child=spawn(executable,["--host","pi",...args],{cwd:env.GEAR_CALLER_CWD,env,signal,stdio:["pipe","pipe","pipe"]});
    let stdout="",stderr="",exceeded=false;
    const timer=setTimeout(()=>{child.kill("SIGTERM");reject(new Error("Pi provider timed out"));},45000);
    for (const [stream,key] of [[child.stdout,"stdout"],[child.stderr,"stderr"]]) {
      stream.on("data",chunk=>{
        if (key === "stdout") stdout+=chunk.toString(); else stderr+=chunk.toString();
        if (stdout.length+stderr.length>1024*1024) {exceeded=true;child.kill("SIGTERM");}
      });
    }
    child.on("error",error=>{clearTimeout(timer);reject(error);});
    child.on("close",code=>{
      clearTimeout(timer);
      if (exceeded) return reject(new Error("Pi provider output exceeds one megabyte"));
      if (code !== 0) return reject(new Error(`Gear failed (${code}): ${stderr.trim() || stdout.trim()}`));
      try {accept(stdout.trim() ? JSON.parse(stdout) : {});} catch {reject(new Error("Gear returned malformed Pi JSON"));}
    });
    child.stdin.on("error",()=>{});
    child.stdin.end(JSON.stringify(payload));
  });
}
