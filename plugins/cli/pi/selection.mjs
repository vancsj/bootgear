import { realpathSync } from "node:fs"
import { resolve } from "node:path"

export function canonical(path) {
  try { return realpathSync(path) } catch { return undefined }
}

// Use Pi's two scopes, including project deltas. Never install a missing package.
export async function resolveSelection(api,root,cwd,agentDir,settingsManager) {
  const errors=settingsManager.drainErrors().map(({scope,path,error})=>String(path??scope)+": "+error.message)
  const resolver=new api.DefaultPackageManager({cwd,agentDir,settingsManager})
  const paths=await resolver.resolve(async()=>"skip")
  const own=entry=>canonical(entry.metadata.packageRoot)===root
  const bridge=paths.extensions.find(entry=>own(entry)&&canonical(entry.path)===resolve(root,"plugins/cli/pi/index.ts"))
  const enabled=paths.skills.filter(entry=>entry.enabled)
  const load=skillPaths=>api.loadSkills({cwd,agentDir,skillPaths,includeDefaults:false}).skills
  const project=bridge?.metadata.scope==="project" &&
    canonical(resolver.getInstalledPath(bridge.metadata.source,"project"))===root
  return {bridge,project,load,enabled,errors:[...new Set(errors)]}
}

export function activePlugins(catalog,selected) {
  const active=new Set(selected)
  const issues=[]
  for (;;) {
    const count=active.size
    for (const name of active) {
      const missing=catalog.plugins[name].dependencies.filter(dep=>!active.has(dep))
      if (missing.length) {
        active.delete(name)
        issues.push(name+" needs "+missing.join(", "))
      }
    }
    if (active.size===count) return {active,issues}
  }
}

export async function selectedInventory(api,root,catalog,pi,ctx,agentDir) {
  const executable=canonical(process.argv[1])
  const standalone=process.versions.bun && process.argv[1]==="/$bunfs/root/pi"
  const flags=standalone || ["dist/cli.js","dist/bundle/cli.js"].some(entry=>executable===resolve(api.getPackageDir(),entry))
    ? api.parseArgs(process.argv.slice(2)) : undefined
  const commands=new Map(pi.getCommands().filter(item=>item.source==="skill").map(item=>[item.name,item.sourceInfo?.path]))
  const selected=new Map(), gaps=new Map(), conflicts=[], notices=[]
  const aliases=new Map()
  for (const [name,plugin] of Object.entries(catalog.plugins)) {
    for (const [alias,path] of Object.entries(plugin.skills)) {
      const file=resolve(root,path)
      aliases.set(file,{name,alias})
      const key="skill:"+alias
      if (!commands.has(key)) gaps.set(file,alias)
      else if (canonical(commands.get(key))!==file) conflicts.push(alias+" at "+(commands.get(key)??"unknown origin"))
      else selected.set(file,name)
    }
  }
  if (conflicts.length) notices.push("Remove conflicting Pi skills and run /reload. "+conflicts.join(", "))
  let project=false, advice
  if (flags) {
    const manager=api.SettingsManager.create(ctx.cwd,agentDir,{projectTrusted:ctx.isProjectTrusted()})
    const result=await resolveSelection(api,root,ctx.cwd,agentDir,manager)
    project=result.project
    if (result.errors.length) {
      notices.push("Fix invalid Pi settings and run /reload. "+result.errors.join(". "))
    } else if (!flags.noSkills && gaps.size && result.bridge?.enabled) {
      const permitted=new Set(result.enabled.map(entry=>canonical(entry.path)))
      // Pi can keep a disabled package's metadata on an explicit --skill.
      for (const skill of result.load(flags.skills??[])) permitted.add(canonical(skill.filePath))
      // A saved explicit path can have top-level metadata. Verify it against the same catalog.
      const additions=[...permitted].filter(file=>gaps.has(file))
      for (const skill of result.load(additions)) {
        const file=canonical(skill.filePath)
        if (file && gaps.get(file)===skill.name && permitted.has(file)) selected.set(file,aliases.get(file).name)
      }
      const enabled=new Set(selected.values())
      const excluded=[...aliases].filter(([path,item])=>enabled.has(item.name)&&!selected.has(path)&&
        !commands.has("skill:"+item.alias)).map(([,item])=>item)
      if (excluded.length) advice="Pi filters exclude "+excluded.map(item=>item.alias).join(", ")+
        ". To add a skill, enable it for this package in pi config and run /reload."
    }
  }
  const {active,issues}=activePlugins(catalog,selected.values())
  if (issues.length) notices.push("Missing dependencies. "+issues.join(". ")+". Enable their skills in pi config and run /reload.")
  const paths=[...selected.keys()].filter(path=>active.has(selected.get(path)))
  const plugins=[...active].map(name=>({name,root:resolve(root,catalog.plugins[name].root),
    version:catalog.plugins[name].version,enabled:true}))
  return {inventory:{plugins,source:root,scope:"session"},notices,advice,project,paths,missing:paths.filter(file=>gaps.has(file))}
}
