// Pi loads a single skill namespace. Derive all views from the shared plugin tree.
import { execFileSync } from 'node:child_process'
import { existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync,
  realpathSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const script = fileURLToPath(import.meta.url)
const output = 'pi/generated'

function files(dir) {
  return readdirSync(dir, { recursive: true, withFileTypes: true })
    .filter(entry => entry.isFile())
    .map(entry => join(entry.parentPath, entry.name)).sort()
}

function build(root) {
  const read = path => JSON.parse(readFileSync(join(root, path), 'utf8'))
  const plugins = {}
  const views = new Map()
  const aliases = new Map()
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
      aliases.set(alias, name + ':' + skill)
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
    let text = bytes.toString()
    for (const [alias, call] of aliases) text = text.replaceAll(call, alias)
    for (const [, link] of text.matchAll(/\]\(([^)#\s]+\.md)(?:#[^)]*)?\)/g)) {
      if (!link.includes(':') && !link.includes('<') && !views.has(join(dirname(path), link)))
        throw new Error('Missing reference in ' + path + ': ' + link)
    }
    views.set(path, Buffer.from(text))
  }
  const catalog = { version: 1, plugins }
  views.set('catalog.json', Buffer.from(JSON.stringify(catalog, null, 2) + '\n'))
  return { catalog, views }
}

export function verifyViews(root) {
  const {catalog, views} = build(root)
  const dir = join(root, output)
  if (!existsSync(dir) || files(dir).length !== views.size ||
      [...views].some(([key, bytes]) => !existsSync(join(dir, key)) || !readFileSync(join(dir, key)).equals(bytes)))
    throw new Error('Missing or stale Pi skills. Run plugins/cli/bin/gear --host pi cli setup --operation repair.')
  return catalog
}

export function generateViews(root) {
  const {views} = build(root)
  const dest = join(root, output)
  if (existsSync(join(root, '.git')) &&
      execFileSync('git', ['ls-files', '--', output], {cwd:root, encoding:'utf8'}).trim())
    throw new Error('Refusing to overwrite tracked Pi files.')
  if (existsSync(dest) && (lstatSync(dest).isSymbolicLink() || !existsSync(join(dest,'catalog.json')) && readdirSync(dest).length))
    throw new Error('Refusing to replace an unrelated Pi directory.')
  const temp = mkdtempSync(join(root, 'pi', '.build-'))
  const old = join(temp, 'previous')
  try {
    for (const [key, bytes] of views) {
      const file = join(temp, 'new', key)
      mkdirSync(dirname(file), { recursive:true })
      writeFileSync(file, bytes)
    }
    if (existsSync(dest)) renameSync(dest, old)
    try { renameSync(join(temp,'new'), dest) }
    catch (error) {
      if (existsSync(old)) renameSync(old, dest)
      throw error
    }
  } finally {
    rmSync(temp, {recursive:true,force:true})
  }
}

if (process.argv[1] && realpathSync(process.argv[1]) === script) {
  const root = dirname(dirname(script))
  if (process.argv[2] === '--check') verifyViews(root)
  else generateViews(root)
}
