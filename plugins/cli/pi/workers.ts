import { existsSync } from "node:fs"
import { join } from "node:path"
import { Type } from "typebox"
import { createAgentSession, DefaultResourceLoader, SessionManager, SettingsManager,
  type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent"
import { workerPool } from "./pool.mjs"

type Profile = { parentSessionId:string, role:string, model:string, effort:string, sessionId?:string, sessionFile?:string }
export type WorkerRow = Profile & { id:string, sessionId:string, sessionFile:string, status:string, error?:string, result?:string }
export type Binding = {
  parentSessionId:string, rootSessionId:string, participant:string, sessionId:string, role:string, readOnly:boolean
}
type Options = {
  skillPaths:()=>string[]
  pendingQuestions:(worker:string)=>unknown[]
  agentDir:string
  bridge:(api:ExtensionAPI,binding:Binding)=>void
  canComplete:(ctx:ExtensionContext,row:WorkerRow)=>Promise<boolean>
  onStatus:(ctx:ExtensionContext,rows:WorkerRow[])=>Promise<unknown>
}

async function openWorker(ctx:ExtensionContext, profile:Profile, {agentDir,bridge,skillPaths}:Options) {
  const {parentSessionId, role, model, effort, sessionFile} = profile
  const cwd = ctx.cwd
  const dir = join(agentDir, "bootgear", "workers", parentSessionId)
  if (sessionFile && !existsSync(sessionFile)) throw Error("Missing worker session file")
  const manager = sessionFile ? SessionManager.open(sessionFile) : SessionManager.create(cwd, dir)
  const sessionId = manager.getSessionId()
  const readOnly = !["impl","writer","fix"].includes(role)
  const binding = {parentSessionId,rootSessionId:parentSessionId,participant:sessionId,sessionId,role,readOnly}
  const marker = "bootgear-owner"
  if (sessionFile) {
    const entry = manager.getEntries().find(e => e.type === "custom" && e.customType === marker)
    const saved = entry?.type === "custom" ? entry.data as Record<string,unknown> : undefined
    if (manager.getCwd() !== cwd || sessionId !== profile.sessionId ||
        Object.entries({...binding,model,effort}).some(([key,value]) => saved?.[key] !== value))
      throw Error("Worker identity or profile mismatch")
  } else manager.appendCustomEntry(marker, {...binding,model,effort})

  const split = model.indexOf("/")
  if (split <= 0 || split === model.length-1) throw Error("Use a provider/model ID")
  const settingsManager = SettingsManager.inMemory({
    defaultProvider:model.slice(0,split), defaultModel:model.slice(split+1), packages:[], retry:{enabled:false}
  })
  const resourceLoader = new DefaultResourceLoader({
    cwd,agentDir,settingsManager,noExtensions:true,noSkills:true,additionalSkillPaths:skillPaths(),noContextFiles:false,
    noPromptTemplates:true,noThemes:true,extensionFactories:[api => { bridge(api,binding) }]
  })
  await resourceLoader.reload()
  const tools = ["read","grep","find","ls","bootgear_gear","bootgear_question"]
  if (!readOnly) tools.push("bash","edit","write")
  const {session} = await createAgentSession({
    cwd,agentDir,settingsManager,resourceLoader,sessionManager:manager,tools,
    thinkingLevel:effort as NonNullable<Parameters<typeof createAgentSession>[0]>["thinkingLevel"]
  })
  try {
    await session.bindExtensions({mode:"print"})
    if (session.model?.provider + "/" + session.model?.id !== model || session.thinkingLevel !== effort)
      throw Error("Unavailable Pi model or thinking level: " + model + " " + effort)
    if (session.getActiveToolNames().some(name => !tools.includes(name)))
      throw Error("Unexpected worker tool")
    return session
  } catch (error) {
    session.dispose()
    throw error
  }
}

export function registerWorkers(pi:ExtensionAPI, options:Options) {
  const pool = workerPool(pi,{...options,open:(ctx:ExtensionContext,row:Profile)=>openWorker(ctx,row,options)})
  const id = Type.String({minLength:1})
  const task = Type.String({minLength:1,description:"Independent brief and permitted evidence"})
  const definitions = {
    limit:["Apply the user’s concurrency limit before launching workers. Existing work finishes normally.",
      Type.Object({count:Type.Integer({minimum:1})})],
    start:["Start an isolated worker. Only impl, writer and fix roles can edit.",Type.Object({
      role:Type.String({minLength:1}),task,model:Type.Optional(Type.String({description:"provider/model"})),
      effort:Type.Optional(Type.String({description:"Pi thinking level"}))
    })],
    status:["List workers and pending questions. Use an ID to recover a completed report after compaction.",Type.Object({id:Type.Optional(id)})],
    wait:["Wait up to 300 seconds. Timeout leaves the worker running.",Type.Object({
      id,seconds:Type.Optional(Type.Integer({minimum:1,maximum:300}))})],
    followup:["Give a loaded worker another task.",Type.Object({id,task})],
    resume:["Reopen a saved worker with its original role and profile.",Type.Object({id,task})],
    abort:["Stop one running worker.",Type.Object({id})]
  } as const
  for (const [action,[description,parameters]] of Object.entries(definitions)) {
    const name = "bootgear_worker_" + action
    pi.registerTool({
      name,label:name,description,parameters,
      // Pi otherwise runs a same-message wait before the resume hook has finished.
      ...(action === "resume" ? {executionMode:"sequential" as const} : {}),
      async execute(_call,args,signal,_update,ctx) {
        const input = action === "start" ? {model:ctx.model && ctx.model.provider+"/"+ctx.model.id,
          effort:pi.getThinkingLevel(),...args} : args
        const workers = await pool.execute(action,input,ctx,signal)
        return {content:[{type:"text",text:JSON.stringify(workers)}],details:action==="limit"?workers:{workers}}
      }
    })
  }
  return pool
}
