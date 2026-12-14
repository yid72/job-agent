import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { deleteAgentSession, formatSalary, listAllJobs, streamAgentChat, type AgentEvent, type StoredJob } from '../api.ts'

type Item =
  | { kind: 'user'; text: string }
  | { kind: 'assistant'; text: string }
  | { kind: 'error'; text: string }
  | {
      kind: 'tool'
      id: string
      name: string
      input: Record<string, unknown>
      server: boolean
      state: 'running' | 'ok' | 'error'
      preview?: string
    }

const TOOL_LABELS: Record<string, string> = {
  list_companies: 'List companies',
  search_jobs: 'Search job boards',
  get_job_details: 'Read posting',
  save_job: 'Save job',
  list_saved_jobs: 'List saved jobs',
  update_job_status: 'Update status',
  get_resume: 'Read resume',
  remember_preference: 'Remember preference',
  web_search: 'Web search',
  web_fetch: 'Fetch web page',
}

const EXAMPLES = [
  'Find Senior/Staff AI infrastructure roles at AI companies in the Bay Area and save the best 3.',
  'Which of my saved jobs are worth applying to first? Check their RTO policies.',
  'Search fintech companies for backend roles in Seattle or remote.',
]

export default function AgentPage() {
  const [items, setItems] = useState<Item[]>([])
  const [input, setInput] = useState('')
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [running, setRunning] = useState(false)
  const [saved, setSaved] = useState<StoredJob[]>([])
  const abortRef = useRef<AbortController | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ block: 'end' })
  }, [items])

  useEffect(() => () => abortRef.current?.abort(), [])

  async function send(text: string) {
    const message = text.trim()
    if (!message || running) return
    setInput('')
    setRunning(true)
    setItems((prev) => [...prev, { kind: 'user', text: message }])

    const savedIds = new Set<string>()
    const pendingSaves = new Map<string, string>() // tool_use id -> job_id
    const controller = new AbortController()
    abortRef.current = controller

    const onEvent = (e: AgentEvent) => {
      switch (e.type) {
        case 'session':
        case 'done':
          setSessionId(e.session_id)
          break
        case 'text':
          setItems((prev) => [...prev, { kind: 'assistant', text: e.text }])
          break
        case 'tool_call':
          if (e.name === 'save_job' && typeof e.input.job_id === 'string') pendingSaves.set(e.id, e.input.job_id)
          setItems((prev) => [
            ...prev,
            {
              kind: 'tool',
              id: e.id,
              name: e.name,
              input: e.input,
              server: !!e.server,
              // Hosted tools (web search/fetch) have already finished when their call arrives.
              state: e.server ? 'ok' : 'running',
            },
          ])
          break
        case 'tool_result': {
          const jobId = pendingSaves.get(e.id)
          if (jobId && !e.is_error) savedIds.add(jobId)
          setItems((prev) =>
            prev.map((it) =>
              it.kind === 'tool' && it.id === e.id
                ? { ...it, state: e.is_error ? 'error' : 'ok', preview: e.preview }
                : it,
            ),
          )
          break
        }
        case 'error':
          setItems((prev) => [...prev, { kind: 'error', text: e.message }])
          break
      }
    }

    try {
      await streamAgentChat(message, sessionId, onEvent, controller.signal)
    } catch (err) {
      const aborted = (err as Error).name === 'AbortError'
      setItems((prev) => [...prev, { kind: 'error', text: aborted ? 'Stopped. This turn was discarded.' : (err as Error).message }])
    } finally {
      // Tools still marked running never got a result (stopped or failed mid-turn).
      setItems((prev) => prev.map((it) => (it.kind === 'tool' && it.state === 'running' ? { ...it, state: 'error' } : it)))
      setRunning(false)
      abortRef.current = null
    }

    if (savedIds.size) {
      try {
        const all = await listAllJobs()
        const fresh = all.filter((j) => savedIds.has(j.id))
        setSaved((prev) => [...fresh, ...prev.filter((j) => !savedIds.has(j.id))])
      } catch {
        // The jobs are saved either way; the panel just won't show them.
      }
    }
  }

  async function reset() {
    abortRef.current?.abort()
    if (sessionId) await deleteAgentSession(sessionId).catch(() => {})
    setSessionId(null)
    setItems([])
    setSaved([])
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    send(input)
  }

  return (
    <section className="agent">
      <header className="page-header">
        <h1>Agent</h1>
        <div className="controls">
          <button onClick={reset} disabled={items.length === 0 && !sessionId}>
            New conversation
          </button>
        </div>
      </header>
      <p className="muted agent-intro">
        Ask in plain language. Claude decides which companies to search, reads postings, and saves the ones it
        recommends to <Link to="/jobs">Matched jobs</Link>. Each turn uses paid API credits.
      </p>

      <div className="agent-body">
        <div className="transcript">
          {items.length === 0 && (
            <div className="examples">
              {EXAMPLES.map((ex) => (
                <button key={ex} onClick={() => send(ex)} disabled={running}>
                  {ex}
                </button>
              ))}
            </div>
          )}
          {items.map((it, i) => (
            <TranscriptItem key={it.kind === 'tool' ? it.id : i} item={it} />
          ))}
          {running && <p className="muted">Working…</p>}
          <div ref={bottomRef} />
        </div>

        {saved.length > 0 && (
          <aside className="saved-panel">
            <h2>Saved by the agent</h2>
            <ul>
              {saved.map((j) => (
                <li key={j.id}>
                  <a href={j.url} target="_blank" rel="noreferrer">
                    {j.title}
                  </a>
                  <div className="muted">
                    <Link to={`/jobs/${encodeURIComponent(j.company)}`} className="name">
                      {j.company}
                    </Link>
                    {j.location && ` · ${j.location}`}
                    {j.workplace && ` · ${j.workplace}`}
                    {formatSalary(j) && ` · ${formatSalary(j)}`}
                  </div>
                </li>
              ))}
            </ul>
          </aside>
        )}
      </div>

      <form className="composer" onSubmit={onSubmit}>
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              send(input)
            }
          }}
          placeholder="e.g. Find staff-level AI infra roles in Seattle (Enter to send, Shift+Enter for a new line)"
          rows={2}
          disabled={running}
        />
        {running ? (
          <button type="button" onClick={() => abortRef.current?.abort()}>
            Stop
          </button>
        ) : (
          <button type="submit" className="primary" disabled={!input.trim()}>
            Send
          </button>
        )}
      </form>
    </section>
  )
}

function TranscriptItem({ item }: { item: Item }) {
  switch (item.kind) {
    case 'user':
      return <div className="msg msg-user">{item.text}</div>
    case 'assistant':
      return <div className="msg msg-assistant">{linkify(item.text)}</div>
    case 'error':
      return <div className="msg error">{item.text}</div>
    case 'tool':
      return (
        <details className={`tool tool-${item.state}`}>
          <summary>
            <span className="tool-dot" aria-hidden />
            {TOOL_LABELS[item.name] ?? item.name}
            <span className="muted tool-arg">{summarizeInput(item.input)}</span>
          </summary>
          <pre>{JSON.stringify(item.input, null, 2)}</pre>
          {item.preview && <pre className="tool-preview">{item.preview}</pre>}
        </details>
      )
  }
}

function summarizeInput(input: Record<string, unknown>): string {
  const parts = Object.entries(input)
    .filter(([, v]) => v !== null && v !== undefined && v !== '')
    .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(', ') : String(v)}`)
  const s = parts.join(' · ')
  return s.length > 90 ? s.slice(0, 90) + '…' : s
}

function linkify(text: string): ReactNode[] {
  return text.split(/(https?:\/\/[^\s)\]]+)/g).map((part, i) =>
    /^https?:\/\//.test(part) ? (
      <a key={i} href={part} target="_blank" rel="noreferrer">
        {part}
      </a>
    ) : (
      part
    ),
  )
}
