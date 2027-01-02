import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"
import { isDeepStrictEqual } from "node:util"
import { activePlugins, canonical, resolveSelection } from "./selection.mjs"

export async function inspectSelection(api,root,cwd,agentDir,scope) {
  const read=()=>api.SettingsManager.create(cwd,agentDir,{projectTrusted:scope==="project"})
  const fields=({packages,skills,extensions})=>({packages,skills,extensions})
  const snapshot=manager=>[fields(manager.getGlobalSettings()),fields(manager.getProjectSettings())]
  const manager=read()
  const before=snapshot(manager)
  const result=await resolveSelection(api,root,cwd,agentDir,manager)
  if (!isDeepStrictEqual(before,snapshot(read()))) throw Error("Pi settings changed during setup. Retry setup.")
  if (!result.bridge?.enabled || result.bridge.metadata.scope!==scope)
    throw Error("Enable the Bootgear extension for this "+scope+" package in pi config. Then retry setup.")
  const catalog=JSON.parse(readFileSync(resolve(root,"pi/generated/catalog.json"),"utf8"))
  const aliases=new Map()
  for (const [name,plugin] of Object.entries(catalog.plugins))
    for (const [alias,path] of Object.entries(plugin.skills)) aliases.set(alias,{name,path:resolve(root,path)})
  const selected=new Set()
  const conflicts=[]
  for (const skill of result.load(result.enabled.map(item=>item.path))) {
    const match=aliases.get(skill.name)
    if (!match) continue
    if (canonical(skill.filePath)!==match.path) conflicts.push(skill.filePath)
    else selected.add(match.name)
  }
  if (conflicts.length) throw Error("Remove conflicting Pi skills in pi config. "+conflicts.join(", "))
  const {active,issues}=activePlugins(catalog,selected)
  return {active:[...active],issues}
}

if (process.argv[1]===fileURLToPath(import.meta.url)) {
  const [sdk,root,agentDir,scope]=process.argv.slice(2)
  import(pathToFileURL(sdk)).then(api=>inspectSelection(api,root,process.cwd(),agentDir,scope))
    .then(result=>console.log(JSON.stringify(result)))
    .catch(error=>{console.error(error.message);process.exitCode=1})
}
