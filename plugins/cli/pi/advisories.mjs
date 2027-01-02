const types=new Set(["bootgear","bootgear-recall","bootgear-poll","bootgear-stop","bootgear-worker","bootgear-worker-question"])
const label="[Bootgear context for the current task. No new user request.]"
const typed=message=>message?.role==="custom" && types.has(message.customType)

export function notice(customType,text,display=false) {
  return {customType,display,content:label+"\n"+JSON.stringify(text),details:{bootgearAdvisory:true}}
}

// Live replay includes old typed entries, but leaves real user text untouched.
export function promptContext(messages) {
  const prompt=messages.map(message=>!typed(message)||message.details?.bootgearAdvisory ? message :
    {...message,...notice(message.customType,message.content,message.display)})
  // Pi can append a startup notice before its initial system message.
  const first=messages.findIndex(message=>!typed(message))
  if (first>0 && messages[first].role==="system") prompt.unshift(...prompt.splice(first,1))
  return prompt
}

function protectBranch(entries) {
  const ids=new Set()
  for (const [i,entry] of entries.entries()) {
    if (entry.type==="custom_message" && types.has(entry.customType)) {
      ids.add(entry.id)
      entries[i]={...entry,content:label}
    } else if (entry.type==="message" && typed(entry.message)) {
      ids.add(entry.id)
      entries[i]={...entry,message:{...entry.message,content:label}}
    }
  }
  for (const [i,entry] of entries.entries())
    if (entry.type==="context_edit" && ids.has(entry.targetId)) entries[i]={...entry,replacement:null}
}

// Pi passes the same preparation arrays to its native summarizers, outside the live context hook.
// Replace only the transient array elements. Branch entries also belong to the session tree.
export function registerContext(pi,inbox) {
  pi.on("turn_end",event=>{
    if (event.outcome!=="completed" || !event.toolResults.length) return
    const content=inbox.take()
    // Pi flushes this queue after every tool result and after all draft editors.
    if (content) pi.sendMessage(notice("bootgear-poll",content),{triggerTurn:false})
  })
  pi.on("context_with_system",({messages})=>({messages:promptContext(messages)}))
  pi.on("session_before_compact",({preparation},ctx)=>{
    try {
      for (const group of [preparation.messagesToSummarize,preparation.turnPrefixMessages])
        for (const [i,message] of group.entries())
          if (typed(message)) group[i]={...message,content:label}
    } catch (error) {
      ctx.ui.notify("Bootgear could not protect compaction input. "+String(error),"error")
      return {cancel:true}
    }
  })
  pi.on("session_before_tree",({preparation},ctx)=>{
    try { protectBranch(preparation.entriesToSummarize) }
    catch (error) {
      ctx.ui.notify("Bootgear could not protect the branch summary. "+String(error),"error")
      return {cancel:true}
    }
  })
}
