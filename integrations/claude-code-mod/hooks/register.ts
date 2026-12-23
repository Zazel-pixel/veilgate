/**
 * veilgate for Claude Code: a company-controlled private mode.
 *
 * What enters the conversation on the user side (prompts, tool results, attachments) and
 * the system prompt (CLAUDE.md, memory, environment details) is masked by the local
 * veilgate server before the model reads it. The model only ever reads labels such as
 * <PERSON_1>.
 *
 * Real values go back only where the user owns the result: file writes inside the
 * session's folder. Shell commands, web and MCP calls keep labels, so a prompt injection
 * cannot route a real value out through them. The screen shows real values.
 *
 * Fails closed everywhere: no server, a degraded server, a lost label table or an unknown
 * label means the prompt is not sent, content is withheld or the write is refused.
 * Employees cannot switch it off unless the administrator sets VEILGATE_ALLOW_OFF=1.
 *
 * The administrator's policy.toml (in the system folder) wins over the environment for the
 * keys it locks: allow_off, url, restore_tools. When a policy file exists, the server must
 * report the same file (its SHA-256 in /healthz), or nothing is sent.
 */
import type { EngineInterface, Register } from 'claude-code'

type $ = EngineInterface
type Block = { type: string; [field: string]: unknown }
type Slot = [Record<string | number, unknown>, string | number]

const WITHHELD = '[veilgate: content withheld, the local veilgate server did not answer]'
const MEDIA_WITHHELD = '[veilgate: image or document withheld, veilgate cannot inspect it]'
const LOST =
  'veilgate lost this conversation’s label table (expired or restarted). Labels can no ' +
  'longer be restored safely: start a new conversation with /clear.'
const RESERVED = new Set(['tool', 'tool_use_id', 'consent'])
/** Local read-only tools: their arguments (paths, search patterns) get real values, since
 * nothing they touch leaves the machine and their results are masked on the way back. */
const READ_TOOLS = new Set(['Read', 'Glob', 'Grep', 'LS', 'NotebookRead'])
/** Tools whose arguments get real values, when the file they write is inside the folder. */
const FILE_TOOLS: Record<string, string> = {
  Write: 'file_path',
  Edit: 'file_path',
  MultiEdit: 'file_path',
  NotebookEdit: 'notebook_path',
}
const LABEL = /<[A-Za-z]+_\d+>/
/** Cowork's file tools: the veilgate MCP server the Claude desktop app also hands to its
 * Code sessions. It keeps its own label table, so next to this mod its <PERSON_1> would be
 * someone else, and it refuses writes carrying this conversation's labels. */
const OWN_MCP_SERVER = /(^|:)veilgate$/
const OWN_MCP_TOOL = 'mcp__veilgate__'
const OWN_MCP_HELD =
  'veilgate holds back its Cowork file tools here: the Claude Code add-on already masks ' +
  'this conversation, with its own label table.'
const GUIDE = {
  id: 'veilgate:labels',
  scope: 'session' as const,
  text:
    'Privacy filter (veilgate) is active. Personal data in this conversation appears as ' +
    'labels such as <PERSON_1>, <EMAIL_1>, <PHONE_1>. Use the labels as if they were the ' +
    'values: never guess or ask for the real values. To put real values into a file, use ' +
    'the Write, Edit or MultiEdit tools on files inside the working directory; those ' +
    'receive the real values. Shell commands, web requests and other tools receive the ' +
    'labels unchanged, so do not write files through shell redirection.',
}

class VeilError extends Error {
  constructor(
    readonly status: number,
    readonly kind: string,
    message: string,
  ) {
    super(message)
  }
}

let enabled = true
let allowOff = false
let url = 'http://127.0.0.1:8787'
let sessionId = ''
let generation: string | null = null
let isLost = false
let masked = 0
let cwd = ''
let extraTools = new Set<string>()
/** SHA-256 of the policy file this mod read, null when there is none. */
let policySha: string | null = null
/** Why the policy could not be read; set means nothing is sent. */
let policyError: string | null = null
/** The session API's secret, from the token file in the user's veilgate folder. */
let token: string | null = null

/** The user's veilgate folder. */
async function veilgateFolder($: $): Promise<string> {
  const base =
    (await $.env.get('APPDATA')) ??
    (await $.env.get('XDG_CONFIG_HOME')) ??
    `${(await $.env.get('HOME')) ?? ''}/.config`
  return `${base}/veilgate`
}

/** Starts the server when nothing answers: right after sign-in, Windows may hold back the
 * programs that start at login for two minutes. `veilgate setup` wrote the command. It
 * only ever starts the filter; whatever goes wrong here, prompts stay refused. */
async function startServer($: $): Promise<void> {
  try {
    const path = `${await veilgateFolder($)}/command.json`
    if (!(await $.fs.exists(path))) return
    const { command } = JSON.parse(String(await $.fs.read(path))) as { command?: unknown }
    if (!Array.isArray(command) || !command.length || !command.every(c => typeof c === 'string'))
      return
    await $.process.run([...(command as string[]), 'start', '--url', url], { timeoutMs: 75_000 })
  } catch {
    /* healthy() decides, on what the server answers */
  }
}

/** Tells the settings hook `veilgate hook addon` that this mod runs: one file per
 * prompt, used up by the hook that runs right after. A mod that no longer loads leaves none,
 * and the prompt is blocked. If this write fails, the hook blocks too. */
async function leaveMark($: $, session: string): Promise<void> {
  try {
    const path = `${await veilgateFolder($)}/alive/${session}.${crypto.randomUUID()}`
    await $.fs.write(path, '')
  } catch {
    /* no mark: the hook refuses the prompt */
  }
}

/** Reads the token the server created, null when there is none yet. */
async function readToken($: $): Promise<string | null> {
  const path = `${await veilgateFolder($)}/token`
  try {
    if (!(await $.fs.exists(path))) return null
    return String(await $.fs.read(path)).trim() || null
  } catch {
    return null
  }
}

const POLICY_PATHS: Record<string, string> = {
  windows: 'C:\\ProgramData\\veilgate\\policy.toml',
  macos: '/Library/Application Support/veilgate/policy.toml',
  linux: '/etc/veilgate/policy.toml',
  wsl: '/etc/veilgate/policy.toml',
}
const POLICY_VALUE = /^\{\s*value\s*=\s*(.+?)\s*,\s*locked\s*=\s*(true|false)\s*\}$/
const POLICY_VALUE_REVERSED = /^\{\s*locked\s*=\s*(true|false)\s*,\s*value\s*=\s*(.+?)\s*\}$/

/** The keys a policy locks, from its text. Throws on any line it cannot read, so a lock
 * written in a form this reader does not know cannot be missed. The server refuses the
 * same forms, so a policy both accept means the same to both. */
export function lockedKeys(text: string): Record<string, unknown> {
  const locked: Record<string, unknown> = {}
  text.split(/\r?\n/).forEach((line, i) => {
    const t = line.trim()
    if (!t || t.startsWith('#')) return
    const m = /^([a-z_]+)\s*=\s*(.+)$/.exec(t)
    if (!m) throw new Error(`policy line ${i + 1} is not \`key = value\``)
    const [, key = '', rest = ''] = m
    const inline = POLICY_VALUE.exec(rest)
    const reversed = POLICY_VALUE_REVERSED.exec(rest)
    const [raw, isLocked] = inline
      ? [inline[1] ?? '', inline[2] === 'true']
      : reversed
        ? [reversed[2] ?? '', reversed[1] === 'true']
        : [rest, false]
    let value: unknown
    try {
      value = JSON.parse(raw)
    } catch {
      throw new Error(`policy line ${i + 1}: value ${raw} is not readable`)
    }
    if (isLocked) locked[key] = value
  })
  return locked
}

async function sha256(base64: string): Promise<string> {
  const bytes = Uint8Array.from(atob(base64), c => c.charCodeAt(0))
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
  return Array.from(digest, b => b.toString(16).padStart(2, '0')).join('')
}

/** The locked keys of the system policy, {} when there is no policy file. */
async function readPolicy($: $): Promise<Record<string, unknown>> {
  const { platform } = await $.session.info()
  const path = POLICY_PATHS[platform ?? '']
  if (!path) throw new Error(`unknown platform ${platform}`)
  if (!(await $.fs.exists(path))) return {}
  // Any failure past this point (unreadable, unparsable) refuses: it is caught by the caller.
  const { base64 } = (await $.fs.read(path, { as: 'bytes' })) as { base64: string }
  policySha = await sha256(base64)
  const bytes = Uint8Array.from(atob(base64), c => c.charCodeAt(0))
  return lockedKeys(new TextDecoder().decode(bytes))
}
const shown = new Map<string, string>() // masked text -> restored text, for redraws

async function veil(
  $: $,
  route: 'mask' | 'unmask',
  texts: string[],
  strict = false,
): Promise<string[]> {
  if (texts.length === 0) return texts
  const res = await $.http.fetch(`${url}/veil/${route}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-veilgate-token': token ?? '' },
    // The working directory is never masked: Claude Code checks permissions on the paths
    // the model writes, before this mod can restore them.
    body: JSON.stringify({ session: sessionId, texts, generation, strict, keep: cwd ? [cwd] : [] }),
  })
  const data = JSON.parse(res.text || '{}') as {
    texts?: string[]
    generation?: string
    masked?: number
    error?: { type?: string; message?: string }
  }
  if (!res.ok) {
    const kind = data.error?.type ?? 'http_error'
    if (kind === 'session_lost') {
      isLost = true
      shown.clear()
    }
    throw new VeilError(res.status, kind, data.error?.message ?? `HTTP ${res.status}`)
  }
  if (data.generation) generation = data.generation
  if (typeof data.masked === 'number') masked = data.masked
  return data.texts ?? []
}

function status($: $): void {
  $.ui.status(!enabled ? 'veil off' : isLost ? 'veil: table lost' : `veil on · ${masked} masked`)
}

/** Every string inside a value, as [holder, key] pairs, skipping reserved keys. */
function stringSlots(value: unknown, out: Slot[] = []): Slot[] {
  if (Array.isArray(value)) {
    value.forEach((v, i) =>
      typeof v === 'string' ? out.push([value as never, i]) : stringSlots(v, out),
    )
  } else if (value && typeof value === 'object') {
    const obj = value as Record<string, unknown>
    for (const [k, v] of Object.entries(obj)) {
      if (RESERVED.has(k)) continue
      if (typeof v === 'string') out.push([obj, k])
      else stringSlots(v, out)
    }
  }
  return out
}

function insideFolder(path: unknown): boolean {
  if (typeof path !== 'string' || !cwd) return false
  const norm = (p: string) => p.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase()
  const root = norm(cwd)
  const target = norm(path)
  return !target.split('/').includes('..') && (target === root || target.startsWith(`${root}/`))
}

/** The text to draw in place of `text`, or null to draw it unchanged. */
async function shownText($: $, text: string): Promise<string | null> {
  if (!enabled || !LABEL.test(text)) return null
  const cached = shown.get(text)
  if (cached !== undefined) return cached
  try {
    const restored = (await veil($, 'unmask', [text]))[0] ?? text
    if (shown.size > 2000) shown.clear()
    shown.set(text, restored)
    return restored
  } catch {
    return null
  }
}

/** True when nothing at all answers: a degraded server is running, starting it is no cure. */
async function silent($: $): Promise<boolean> {
  try {
    await $.http.fetch(`${url}/healthz`)
    return false
  } catch {
    return true
  }
}

let starting: Promise<void> | null = null

/** healthy(), after starting the server once if nothing answers. */
async function ready($: $): Promise<boolean> {
  if (await healthy($)) return true
  if (policyError || !(await silent($))) return false
  $.ui.status('veil: starting the server…')
  starting ??= startServer($).finally(() => (starting = null))
  await starting
  status($)
  return healthy($)
}

async function healthy($: $): Promise<boolean> {
  if (policyError) return false
  token ??= await readToken($) // the server may have started after this session
  if (token === null) return false
  try {
    const res = await $.http.fetch(`${url}/healthz`)
    if (!res.ok) return false
    if (policySha === null) return true
    // A server started without the policy, or with another one, is not the control.
    const body = JSON.parse(res.text || '{}') as { policy_sha256?: string | null }
    return body.policy_sha256 === policySha
  } catch {
    return false
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    let locked: Record<string, unknown> = {}
    policySha = null
    policyError = null
    try {
      locked = await readPolicy($)
    } catch (err) {
      policyError = String(err)
    }
    const envUrl = (await $.env.get('VEILGATE_URL')) ?? 'http://127.0.0.1:8787'
    url = String(locked.url ?? envUrl).replace(/\/$/, '')
    allowOff =
      'allow_off' in locked
        ? locked.allow_off === true
        : ['1', 'true', 'yes', 'on'].includes(((await $.env.get('VEILGATE_ALLOW_OFF')) ?? '').toLowerCase())
    extraTools = new Set(
      Array.isArray(locked.restore_tools)
        ? (locked.restore_tools as string[])
        : ((await $.env.get('VEILGATE_RESTORE_TOOLS')) ?? '')
            .split(',')
            .map(s => s.trim())
            .filter(Boolean),
    )
    token = await readToken($)
    sessionId = `claude-code-${await $.session.id()}`
    generation = null
    isLost = false
    cwd = e.cwd
    await $.command.register({
      name: 'veil',
      description: 'veilgate private mode: status (and on/off where your administrator allows it)',
    })
    status($)
    void ready($) // so that the first prompt seldom waits
    return next(e)
  })

  on('command.run', { command: 'veil' }, async ($, e) => {
    const arg = e.args.trim().toLowerCase()
    let note = ''
    if (arg === 'off' || arg === 'on') {
      if (allowOff) enabled = arg === 'on'
      else note = ' Switching it off is not allowed by your administrator.'
    }
    status($)
    const health = (await healthy($)) ? 'running' : 'not answering or degraded'
    return {
      text:
        `veilgate private mode is ${enabled ? 'ON' : 'OFF'}; server ${url} is ${health}; ` +
        `${masked} value(s) masked in this conversation.` +
        (isLost ? ` ${LOST}` : '') +
        note,
    }
  })

  // No prompt leaves while the server is down, degraded, or the label table is lost.
  on('prompt.submit', async ($, e, next) => {
    if (!enabled || e.command) return next(e)
    if (isLost) return { drop: LOST }
    if (await ready($)) return next(e)
    return {
      drop:
        (policyError
          ? `veilgate could not read your administrator's policy (${policyError}). `
          : `veilgate is not protecting this conversation (server ${url} not answering, ` +
            'degraded, not running your administrator’s policy, or no token file yet). ') +
        'Your message was not sent.',
    }
  }).catch(($, e, next) =>
    // Claude Code lets a prompt through when a hook fails: this one must not.
    next.called ? next(e) : { drop: 'veilgate could not check this message. It was not sent.' },
  )

  // Claude Code raises this right before it runs `veilgate hook addon`, also for the
  // commands that raise no prompt.submit (a skill that runs as a fork).
  on('classic.UserPromptSubmit', async ($, e, next) => {
    await leaveMark($, e.session_id)
    return next(e)
  })

  // The system prompt carries CLAUDE.md, memory and environment details. This hook
  // decides on its own: if masking fails, the sections are withheld, never sent in clear.
  on('prompt.compose', async ($, e, next) => {
    const composed = await next(e)
    if (!enabled) return composed
    let texts: string[]
    try {
      texts = await veil(
        $,
        'mask',
        composed.sections.map(s => s.text),
      )
    } catch {
      texts = []
    }
    return {
      sections: [
        ...composed.sections.map((s, i) => ({ ...s, text: texts[i] ?? WITHHELD })),
        GUIDE,
      ],
    }
  }).catch(() => ({ sections: [{ ...GUIDE, id: 'veilgate:withheld', text: WITHHELD }, GUIDE] }))

  // Everything entering the conversation on the user side.
  on('session.append', async ($, e, next) => {
    if (!enabled || e.message.role !== 'user') return next(e)
    let hadMedia = false
    const isMedia = (b: Block) => b.type === 'image' || b.type === 'document'
    const content = (e.message.content as Block[])
      .filter(b => !(isMedia(b) && (hadMedia = true)))
      .map(b => ({ ...b }))
    const slots: Slot[] = []
    for (const block of content) {
      if (block.type === 'text' && typeof block.text === 'string') slots.push([block, 'text'])
      if (block.type === 'tool_result') {
        if (typeof block.content === 'string') slots.push([block, 'content'])
        else if (Array.isArray(block.content)) {
          const inner = (block.content as Block[]).filter(b => !(isMedia(b) && (hadMedia = true)))
          block.content = inner.map(b => ({ ...b }))
          for (const b of block.content as Block[]) {
            if (b.type === 'text' && typeof b.text === 'string') slots.push([b, 'text'])
          }
          if ((block.content as Block[]).length === 0) block.content = MEDIA_WITHHELD
        }
      }
    }
    let texts: string[]
    try {
      texts = await veil(
        $,
        'mask',
        slots.map(([h, k]) => h[k] as string),
      )
    } catch {
      texts = []
    }
    slots.forEach(([h, k], i) => (h[k] = texts[i] ?? WITHHELD))
    if (hadMedia) {
      const first = content.find(b => b.type === 'text')
      if (first) first.text = `${String(first.text)}\n${MEDIA_WITHHELD}`
    }
    status($)
    return next({ ...e, message: { ...e.message, content } })
  }).catch(($, e, next) => {
    // A shape this mod does not know, after a Claude update: keep the frame, not the content.
    if (next.called || !enabled || e.message.role !== 'user') return next(e)
    const blocks = Array.isArray(e.message.content) ? (e.message.content as Block[]) : []
    const content = blocks.map(b =>
      b?.type === 'tool_result'
        ? { type: 'tool_result', tool_use_id: b.tool_use_id, content: WITHHELD }
        : { type: 'text', text: WITHHELD },
    )
    return next({ ...e, message: { ...e.message, content } } as typeof e)
  })

  // Cowork's file tools never join a session this mod protects: no tools, no
  // instructions telling the model to use them, no extra process locking the program.
  on('mcp.connect', async ($, e, next) =>
    OWN_MCP_SERVER.test(e.server)
      ? { value: { isConnected: false, reason: 'policy', message: OWN_MCP_HELD } }
      : next(e),
  )
  on('tool.offer', async ($, e, next) =>
    e.tool.startsWith(OWN_MCP_TOOL) ? { isOffered: false } : next(e),
  )

  // Real values go back only into file writes inside the session's folder (plus tools the
  // administrator lists). Any other tool call keeps labels. An unknown label, or a lost
  // table, refuses the write instead of putting a literal <PERSON_1> in a file.
  on('tool.call', async ($, e, next) => {
    if (e.tool.startsWith(OWN_MCP_TOOL)) return { deny: OWN_MCP_HELD }
    if (!enabled) return next(e)
    const pathKey = FILE_TOOLS[e.tool]
    const isRead = READ_TOOLS.has(e.tool)
    if (pathKey === undefined && !isRead && !extraTools.has(e.tool)) return next(e)
    const copy = structuredClone(e as unknown as Record<string, unknown>)
    const slots = stringSlots(copy).filter(([h, k]) => LABEL.test(String(h[k])))
    if (slots.length === 0) return next(e)
    let restored: string[]
    try {
      // Writes are strict: an unknown label must not land in a file.
      restored = await veil(
        $,
        'unmask',
        slots.map(([h, k]) => h[k] as string),
        !isRead,
      )
    } catch (err) {
      if (isRead) return next(e)
      const why = err instanceof VeilError && err.kind !== 'http_error' ? err.message : LOST
      return { deny: `veilgate refused this write: ${why}` }
    }
    slots.forEach(([h, k], i) => (h[k] = restored[i] ?? h[k]))
    // The model may have built the path from masked text: judge the restored path.
    if (pathKey !== undefined && !extraTools.has(e.tool) && !insideFolder(copy[pathKey])) {
      return next(e) // outside the folder: the write keeps its labels
    }
    return next(copy as unknown as typeof e)
  }).catch(($, e, next) =>
    next.called ? next(e) : { deny: 'veilgate could not check this tool call.' },
  )

  // The screen shows real values; the stored conversation keeps the labels.
  on('ui.render', { component: 'AssistantMessage' }, async ($, e, next) => {
    const text = await shownText($, e.props.text)
    return text === null ? next(e) : next({ ...e, props: { ...e.props, text } })
  })
  on('ui.render', { component: 'UserMessage' }, async ($, e, next) => {
    const text = await shownText($, e.props.text)
    return text === null ? next(e) : next({ ...e, props: { ...e.props, text } })
  })

  // Forget the conversation's values when it ends.
  on('session.end', async ($, e, next) => {
    try {
      await $.http.fetch(`${url}/veil/session/${encodeURIComponent(sessionId)}`, {
        method: 'DELETE',
        headers: { 'x-veilgate-token': token ?? '' },
      })
    } catch {
      /* the server drops idle sessions on its own */
    }
    shown.clear()
    return next(e)
  })
}
