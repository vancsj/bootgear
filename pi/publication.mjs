// Pi updates run git clean -fdx. Keep the writer lock and rollback copy outside that tree.
import { execFileSync, spawnSync } from "node:child_process"
import { createHash } from "node:crypto"
import { copyFileSync, existsSync, statSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync,
  realpathSync, renameSync, rmSync, writeFileSync } from "node:fs"
import { dirname, join, relative } from "node:path"

export const digest=bytes=>createHash("sha256").update(bytes).digest("hex")
const finder=entry=>entry.isFile() && entry.name===".DS_Store"

function git(root,...args) {
  return execFileSync("git",args,{cwd:root,encoding:"utf8",env:{...process.env,GIT_NO_LAZY_FETCH:"1"}}).trim()
}

function stateDir(root) {
  let base=join(root,"pi")
  if (existsSync(join(root,".git"))) {
    const gitDir=git(root,"rev-parse","--absolute-git-dir")
    // Linked worktrees can keep Git metadata on a different volume.
    base=statSync(gitDir).dev===statSync(base).dev ? gitDir : dirname(root)
    if (statSync(base).dev!==statSync(join(root,"pi")).dev)
      throw Error("Bootgear needs writable recovery space on the checkout volume beside "+root)
  }
  return join(base,".bootgear-views-"+digest(realpathSync(root)).slice(0,24))
}

function tree(dir) {
  const stat=lstatSync(dir,{throwIfNoEntry:false})
  if (!stat) return []
  if (!stat.isDirectory()) throw Error("Move the unrelated file or link aside: "+dir)
  return readdirSync(dir,{recursive:true,withFileTypes:true})
}

export function current(dir,views) {
  try {
    const entries=tree(dir).filter(entry=>!finder(entry))
    if (entries.filter(e=>!e.isDirectory()).length!==views.size) return false
    return entries.every(e=>e.isDirectory() || e.isFile() && views.has(relative(dir,join(e.parentPath,e.name)))) &&
      [...views].every(([key,bytes])=>readFileSync(join(dir,key)).equals(bytes))
  } catch (error) {
    if (error.code==="ENOENT") return false
    throw error
  }
}

export function replaceAliases(text,plugins) {
  for (const [name,plugin] of Object.entries(plugins)) {
    const prefix="bootgear-"+name+"-"
    for (const alias of Object.keys(plugin.skills))
      text=text.replaceAll(name+":"+alias.slice(prefix.length),alias)
  }
  return text
}

function legacyBlob(root,blob,limit) {
  const options={cwd:root,stdio:"pipe",env:{...process.env,GIT_NO_LAZY_FETCH:"1"}}
  try {
    // Rendering only expands aliases. A larger source cannot match this view.
    if (Number(execFileSync("git",["cat-file","-s",blob],options))>limit) return
    return execFileSync("git",["cat-file","blob",blob],{...options,maxBuffer:Math.max(1,limit)})
  } catch {
    // A missing object does not rule out an earlier exact match.
    return undefined
  }
}

// Older catalogs omitted file digests. A user may have skipped updates
// between the last generation and the deletion of the source file.
function legacyFile(root,key,path,plugins) {
  const [name,area,alias,...rest]=key.split("/")
  if (!Object.hasOwn(plugins,name) || !existsSync(join(root,".git"))) return false
  const skill=alias?.slice(("bootgear-"+name+"-").length)
  let source
  if (area==="references") source="plugins/"+key
  else if (area==="skills" && rest.length && skill && Object.hasOwn(plugins[name].skills,alias))
    source=join("plugins",name,"skills",skill,...rest)
  else return false
  try {
    const history=git(root,"--literal-pathspecs","log","--first-parent","--format=",
      "--no-renames","--raw","--no-abbrev","-z","--",source).split("\0")
    if (history[1]!==source || !/^:100(?:644|755) 000000 [0-9a-f]+ 0+ D$/.test(history[0])) return false
    const view=readFileSync(path)
    for (let i=0;i+1<history.length;i+=2) {
      const blob=history[i].match(/^:100(?:644|755) \d+ ([0-9a-f]+) /)?.[1]
      if (!blob || history[i+1]!==source) continue
      const bytes=legacyBlob(root,blob,view.length)
      if (!bytes) continue
      if (!key.endsWith(".md")) {
        if (view.equals(bytes)) return true
        continue
      }
      let text=bytes.toString()
      if (area==="skills" && rest.length===1 && rest[0]==="SKILL.md") {
        if (!text.startsWith("---\nname: "+skill+"\n")) continue
        text=text.replace("name: "+skill,"name: "+alias)
      }
      if (view.equals(Buffer.from(replaceAliases(text,plugins)))) return true
    }
    return false
  } catch { return false }
}

function owned(root,dir,views) {
  const entries=tree(dir).filter(entry=>!finder(entry))
  if (!entries.length) return
  function refuse() {
    throw Error("Move the unrelated Pi directory aside before retrying: "+dir)
  }
  if (entries.some(e=>!e.isDirectory()&&!e.isFile())) refuse()
  const catalog=join(dir,"catalog.json")
  const known=new Set(views.keys())
  if (existsSync(catalog)) {
    let data
    try { data=JSON.parse(readFileSync(catalog,"utf8")) } catch { refuse() }
    if (data?.version!==1 || !data.plugins?.cli?.skills?.["bootgear-cli-gear"]) refuse()
    for(const [name,plugin] of Object.entries(data.plugins)) {
      if (!/^[a-z0-9-]+$/.test(name) || plugin?.root!=="plugins/"+name || !plugin.skills) refuse()
      for(const [alias,path] of Object.entries(plugin.skills)) {
        const key=join(name,"skills",alias,"SKILL.md")
        if (!alias.startsWith("bootgear-"+name+"-") || !/^[a-z0-9-]+$/.test(alias) || path!=="pi/generated/"+key) refuse()
      }
    }
    if (data.files===undefined) {
      for (const entry of entries.filter(e=>e.isFile())) {
        const path=join(entry.parentPath,entry.name)
        const key=relative(dir,path)
        if (!known.has(key) && legacyFile(root,key,path,data.plugins)) known.add(key)
      }
    }
    // Only discard an obsolete resource if it still matches its generated content.
    for (const [key,hash] of Object.entries(data.files??{})) {
      if (views.has(key)) continue
      const [plugin,area,...rest]=key.split("/")
      if (!Object.hasOwn(data.plugins,plugin) || !["skills","references"].includes(area) ||
          !rest.length || rest.some(part=>!part||part==="."||part==="..")) refuse()
      const path=join(dir,key)
      if (existsSync(path) && digest(readFileSync(path))!==hash) refuse()
      known.add(key)
    }
  } else {
    if (!entries.some(e=>e.name==="SKILL.md")) refuse()
    for (const e of entries.filter(e=>e.isFile())) {
      const path=join(e.parentPath,e.name)
      if (!views.get(relative(dir,path))?.equals(readFileSync(path))) refuse()
    }
  }
  const directories=new Set()
  for (const key of known)
    for (let parent=dirname(key);parent!==".";parent=dirname(parent)) directories.add(parent)
  for (const e of entries)
    if (!(e.isFile()?known:directories).has(relative(dir,join(e.parentPath,e.name)))) refuse()
}

export function regenerate(root) {
  const state=stateDir(root)
  mkdirSync(state,{recursive:true,mode:0o700})
  if (!lstatSync(state).isDirectory()) throw Error("Invalid Pi recovery directory: "+state)
  const lock=join(state,"lock")
  const [program,...args]=process.platform==="darwin"?["lockf","-k","-t","15"]:["flock","-n"]
  const writer=`import { build } from "./pi/generate-views.mjs"
    import { publish } from "./pi/publication.mjs"
    try { publish(process.cwd(),build(process.cwd()).views) }
    catch (error) { console.error(error.message); process.exitCode=2 }`
  const deadline=performance.now()+15000
  for (;;) {
    const child=spawnSync(program,[...args,lock,process.execPath,"--input-type=module","-e",writer],
      {cwd:root,encoding:"utf8",stdio:"pipe"})
    if (child.error?.code==="ENOENT")
      throw Error("Install "+program+" and retry Pi skill generation.")
    if (child.error) throw child.error
    if (child.status===0) return
    if (program!=="flock" || child.status!==1 || child.stderr.trim())
      throw Error(child.stderr.trim() || "Could not refresh "+join(root,"pi/generated"))
    if (performance.now()>=deadline) throw Error("Pi skill generation is busy. Retry when it finishes.")
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,50)
  }
}

export function publish(root,views) {
  const dest=join(root,"pi/generated")
  const state=stateDir(root)
  const backup=join(state,"previous")
  if (existsSync(join(root,".git")) && git(root,"ls-files","--","pi/generated"))
    throw Error("Move tracked Pi files out of pi/generated before retrying.")
  if (lstatSync(backup,{throwIfNoEntry:false})) {
    owned(root,backup,views)
    if (!lstatSync(dest,{throwIfNoEntry:false})) renameSync(backup,dest)
    else {
      owned(root,dest,views)
      rmSync(backup,{recursive:true})
    }
  }
  if (current(dest,views)) return
  owned(root,dest,views)
  const temp=mkdtempSync(join(state,"build-"))
  try {
    for (const [key,bytes] of views) {
      const path=join(temp,key)
      mkdirSync(dirname(path),{recursive:true})
      writeFileSync(path,bytes)
    }
    for (const entry of tree(dest).filter(finder)) {
      const metadata=join(entry.parentPath,entry.name)
      const copy=join(temp,relative(dest,metadata))
      mkdirSync(dirname(copy),{recursive:true})
      copyFileSync(metadata,copy)
    }
    if (!current(temp,views)) throw Error("Incomplete Pi view build")
    owned(root,dest,views)
    if (existsSync(dest)) renameSync(dest,backup)
    try { renameSync(temp,dest) }
    catch (error) {
      if (existsSync(backup) && !existsSync(dest)) renameSync(backup,dest)
      throw error
    }
    rmSync(backup,{recursive:true,force:true})
  } finally {
    rmSync(temp,{recursive:true,force:true})
  }
}
