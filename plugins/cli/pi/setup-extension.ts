// Run only in the disposable, offline profile created by setup.
import { writeFileSync } from "node:fs"
import { DefaultPackageManager, SettingsManager, loadSkills, type ExtensionAPI } from "@earendil-works/pi-coding-agent"
import { inspectSelection } from "./setup-selection.mjs"

export default function setupProbe(pi:ExtensionAPI) {
  if (!process.env.BOOTGEAR_PI_PROBE) return
  const [root,cwd,agentDir,scope]=JSON.parse(process.env.BOOTGEAR_PI_PROBE)
  pi.on("session_start",async()=>{
    const result=await inspectSelection({DefaultPackageManager,SettingsManager,loadSkills},root,cwd,agentDir,scope)
      .catch(error=>({error:String(error)}))
    writeFileSync("selection.json",JSON.stringify(result),{flag:"wx"})
  })
}
