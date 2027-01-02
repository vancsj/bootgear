// Pi loads a single skill namespace. Derive all views from the shared plugin tree.
import { existsSync, readFileSync, readdirSync, realpathSync } from "node:fs"
import { current, digest, regenerate, replaceAliases } from "./publication.mjs"
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const script = fileURLToPath(import.meta.url)
const output = 'pi/generated'

function files(dir) {
  return readdirSync(dir, { recursive: true, withFileTypes: true })
    .filter(entry => entry.isFile() && entry.name !== ".DS_Store")
    .map(entry => join(entry.parentPath, entry.name)).sort()
}

export function build(root) {
  const read = path => JSON.parse(readFileSync(join(root, path), 'utf8'))
  const plugins = {}
  const views = new Map()
  const aliases = new Set()
  for (const { name, source } of read('.claude-plugin/marketplace.json').plugins) {
    if (!/^[a-z0-9-]+$/.test(name) || source !== './plugins/' + name || plugins[name])
      throw new Error('Invalid Bootgear plugin: ' + name)
    const manifest = read(source + '/.claude-plugin/plugin.json')
    const {version, dependencies = []} = manifest
    if (manifest.name !== name || version !== read(source + '/.codex-plugin/plugin.json').version)
      throw new Error('Plugin identity or version mismatch: ' + name)
    const skills = {}
    plugins[name] = {root: 'plugins/' + name, version, dependencies, skills}
    const base = join(root, source)
    for (const entry of readdirSync(join(base, 'skills'), {withFileTypes:true})) {
      if (!entry.isDirectory()) continue
      const skill = entry.name
      const alias = 'bootgear-' + name + '-' + skill
      if (alias.length > 64 || !/^[a-z0-9]+(-[a-z0-9]+)*$/.test(alias) || aliases.has(alias))
        throw new Error('Invalid or duplicate Pi skill: ' + alias)
      aliases.add(alias)
      const dir = join(base, 'skills', skill)
      const dest = join(name, 'skills', alias)
      skills[alias] = join(output, dest, 'SKILL.md')
      for (const file of files(dir)) views.set(join(dest, file.slice(dir.length + 1)), readFileSync(file))
      const key = join(dest, 'SKILL.md')
      const text = views.get(key)?.toString()
      if (!text?.startsWith('---\nname: ' + skill + '\n')) throw new Error('Invalid skill header: ' + key)
      views.set(key, Buffer.from(text.replace('name: ' + skill, 'name: ' + alias)))
    }
    const references = join(base, 'references')
    if (existsSync(references)) {
      for (const file of files(references)) views.set(join(name, file.slice(base.length + 1)), readFileSync(file))
    }
  }
  for (const [path, bytes] of views) {
    if (!path.endsWith('.md')) continue
    const text = replaceAliases(bytes.toString(),plugins)
    for (const [, link] of text.matchAll(/\]\(([^)#\s]+\.md)(?:#[^)]*)?\)/g)) {
      if (!link.includes(':') && !link.includes('<') && !views.has(join(dirname(path), link)))
        throw new Error('Missing reference in ' + path + ': ' + link)
    }
    views.set(path, Buffer.from(text))
  }
  const filesByPath = Object.fromEntries([...views].map(([path,bytes]) => [path,digest(bytes)]))
  const catalog = { version: 1, plugins, files: filesByPath }
  views.set('catalog.json', Buffer.from(JSON.stringify(catalog, null, 2) + '\n'))
  return { catalog, views }
}

export function verifyViews(root, {repair = false} = {}) {
  const {catalog, views} = build(root)
  if (current(join(root,output),views)) return catalog
  if (!repair) throw new Error('Missing or stale Pi skills. Run plugins/cli/bin/gear --host pi cli setup --operation repair.')
  regenerate(root)
  return verifyViews(root)
}

if (!process.versions.bun && process.argv[1] && existsSync(process.argv[1]) && realpathSync(process.argv[1]) === script) {
  const root = dirname(dirname(script))
  try {
    const catalog = verifyViews(root,{repair:process.argv[2] !== '--check'})
    if (process.argv[2] === '--startup') console.log(JSON.stringify(catalog))
  } catch (error) {
    console.error(error.message)
    process.exitCode = 1
  }
}
