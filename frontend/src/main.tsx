import { useEffect, useRef, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Activity,
  ArrowUp,
  ArrowUpRight,
  ChevronRight,
  CircleDot,
  Database,
  Flag,
  GitBranch,
  History,
  MessageSquare,
  PanelLeft,
  Plus,
  Radio,
  RefreshCw,
  SlidersHorizontal,
  Sparkle,
  Trash2,
  TriangleAlert,
  Workflow,
  X,
} from 'lucide-react'
import { api, type Exchange, type Health, type Preferences, type Turn } from './api'
import { Answer, Inspector } from './Results'
import '@fontsource-variable/dm-sans/index.css'
import './style.css'

const prompts = [
  { title: 'Open issues', text: 'List all currently open issues.', icon: CircleDot },
  { title: 'Milestones', text: 'List all milestones and their deadlines.', icon: Flag },
  { title: 'Release risks', text: 'What could block the next release?', icon: TriangleAlert },
]

function Welcome() {
  return (
    <div className="welcome">
      <svg className="wave" viewBox="0 0 1200 210" preserveAspectRatio="none" aria-hidden="true">
        {Array.from({ length: 32 }, (_, i) => (
          <path
            key={i}
            stroke={i < 16 ? '#8271fd' : '#619cff'}
            d={
              'M-30 ' +
              (55 + i * 3) +
              ' C200 ' +
              (220 - i * 6) +
              ' 234 ' +
              (-50 + i * 7) +
              ' 435 ' +
              (110 + i * 1.1) +
              ' S720 ' +
              (200 - i * 6) +
              ' 817 ' +
              (102 - i * 1.6) +
              ' S1040 ' +
              (-45 + i * 9) +
              ' 1240 ' +
              (135 - i * 2)
            }
          />
        ))}
      </svg>
      <div className="orb">
        <Activity />
        <Sparkle />
        <Sparkle />
      </div>
      <h1>What’s happening in your project?</h1>
      <p>Ask about issues, milestones, and blockers. Get answers with sources.</p>
    </div>
  )
}

function Workspace({
  health,
  reconnect,
  online,
}: {
  health?: Health
  reconnect: () => void
  online: boolean
}) {
  const [session, setSession] = useState('main')
  const [sessions, setSessions] = useState<string[]>(['main'])
  const [turns, setTurns] = useState<Turn[]>([])
  const [prefs, setPrefs] = useState<Preferences>({})
  const [logs, setLogs] = useState<Record<string, Exchange[]>>({})
  const entries = Object.hasOwn(logs, session) ? logs[session] : []
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [menu, setMenu] = useState(false)
  const [selection, setSelection] = useState<Exchange>()
  const dialog = useRef<HTMLDialogElement>(null)
  const inspector = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const end = useRef<HTMLDivElement>(null)
  const busy = !!pending || saving
  const repo = health?.repository || ''
  const [owner, name] = repo.split('/')
  const display = (id: string) => (id === 'main' ? 'Main session' : id)

  useEffect(() => {
    if (!health) return
    let current = true
    setLoading(true)
    setError('')
    setTurns([])
    Promise.all([api.history(session), api.prefs()])
      .then(([history, preferences]) => {
        if (current) {
          setTurns(history)
          setPrefs(preferences)
        }
      })
      .catch((e) => {
        if (current) setError(e.message)
      })
      .finally(() => {
        if (current) setLoading(false)
      })
    return () => {
      current = false
    }
  }, [health, session])

  useEffect(() => {
    if (pending || entries.length) end.current?.scrollIntoView({ block: 'end', inline: 'nearest' })
  }, [pending, entries.length, session])

  function switchTo(id: string) {
    if (busy) return
    setSessions((list) => [id, ...list.filter((x) => x !== id)])
    setSession(id)
    setDraft('')
    setMenu(false)
    dialog.current?.close()
  }

  async function manage(action: () => Promise<void>) {
    setSaving(true)
    setError('')
    try {
      await action()
    } catch (e) {
      setError((e as Error).message)
      setMenu(false)
    } finally {
      setSaving(false)
    }
  }

  async function send(event: FormEvent) {
    event.preventDefault()
    const question = draft.trim()
    if (!question || busy || !online || loading) return
    setError('')
    setDraft('')
    setPending(question)
    try {
      const result = await api.chat(session, question)
      setLogs((old) => ({ ...old, [session]: [...entries, { question, result }] }))
      try {
        setTurns(await api.history(session))
      } catch {
        setError('Answer received. Refresh to reload the history summary.')
      }
    } catch (e) {
      setDraft(question)
      if ((e as Error).message.startsWith('Cannot reach')) reconnect()
      else setError((e as Error).message)
    } finally {
      setPending('')
    }
  }

  function inspect(entry?: Exchange) {
    setSelection(entry)
    inspector.current?.showModal()
  }

  const empty = !entries.length && !pending
  const composer = (
    <form className="composer" onSubmit={send}>
      <textarea
        aria-label="Question"
        placeholder="Ask about your project…"
        ref={input}
        value={draft}
        maxLength={1000}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault()
            e.currentTarget.form?.requestSubmit()
          }
        }}
      />
      <div className="actions">
        <Database /> Repository context
        <small>{draft.length > 800 ? draft.length + '/1000' : 'Enter to send'}</small>
        <button
          className="send"
          aria-label="Send question"
          disabled={!online || busy || loading || !draft.trim()}
        >
          <ArrowUp />
        </button>
      </div>
    </form>
  )

  return (
    <div
      className={'shell' + (menu ? ' menu' : '')}
      onKeyDown={(e) => {
        if (e.key === 'Escape') setMenu(false)
      }}
    >
      {menu && (
        <button className="shade" aria-label="Dismiss sidebar" onClick={() => setMenu(false)} />
      )}
      <aside>
        <div className="brand">
          <span className="logo">
            <Activity />
          </span>
          PulseAI
          <button className="mobile" aria-label="Close sidebar" onClick={() => setMenu(false)}>
            <X />
          </button>
        </div>
        <h4>Repository</h4>
        <div className="repo">
          <GitBranch />
          <div>
            <strong>{name || 'No connection'}</strong>
            <small>{owner || 'Local API'}</small>
          </div>
        </div>
        <button
          className="new"
          disabled={!online || busy}
          onClick={() => dialog.current?.showModal()}
        >
          <Plus />
          New session
        </button>
        <h4>Sessions</h4>
        <nav>
          {sessions.map((id) => (
            <button
              key={id}
              className={id === session ? 'active' : ''}
              disabled={busy}
              onClick={() => switchTo(id)}
            >
              <MessageSquare />
              <span>{display(id)}</span>
            </button>
          ))}
        </nav>
        <details className="history">
          <summary>
            <History />
            Memory history
            <ChevronRight />
          </summary>
          {loading ? (
            <p>{health ? 'Loading…' : 'Connect to load history.'}</p>
          ) : turns.length ? (
            <>
              {turns.map((turn, i) => (
                <p key={i}>
                  <b>{turn.intent}</b> {turn.entities.join(', ')}
                </p>
              ))}
              <button
                disabled={busy}
                onClick={() => {
                  if (confirm('Clear saved summaries and visible chat for ' + session + '?'))
                    void manage(async () => {
                      await api.clear(session)
                      setTurns([])
                      setLogs((old) => ({ ...old, [session]: [] }))
                    })
                }}
              >
                <Trash2 />
                Clear history
              </button>
            </>
          ) : (
            <p>No saved turns yet.</p>
          )}
        </details>
        <div className="bottom">
          <h3>
            <SlidersHorizontal />
            Preferences
          </h3>
          {(['detail', 'sources'] as const).map((key) => (
            <label key={key}>
              {key === 'detail' ? 'Answer detail' : 'Sources'}
              <select
                disabled={!online || busy || loading}
                value={prefs[key] ?? ''}
                onChange={(e) => {
                  const v = e.target.value
                  void manage(async () => setPrefs(await api.save(key, v)))
                }}
              >
                <option value="">Default</option>
                {(key === 'detail' ? ['concise', 'detailed'] : ['compact', 'full']).map((v) => (
                  <option key={v} value={v}>
                    {v[0].toUpperCase() + v.slice(1)}
                  </option>
                ))}
              </select>
            </label>
          ))}
          <small>Saved across sessions in this repo</small>
          <div className="connection">
            <i className={online ? 'online' : ''} />
            {online ? 'Backend online' : 'Backend offline'}
            <button aria-label="Refresh connection" disabled={busy} onClick={reconnect}>
              <RefreshCw />
            </button>
          </div>
        </div>
      </aside>
      <main>
        <header>
          <button className="mobile" aria-label="Open sidebar" onClick={() => setMenu(true)}>
            <PanelLeft />
          </button>
          <MessageSquare />
          <b>Chat</b>
          <ChevronRight />
          <span>{display(session)}</span>
          {health && (
            <small>
              <Radio />
              {health.mode.toUpperCase()}
            </small>
          )}
          <button
            className="inspect"
            onClick={() => inspect(entries.at(-1))}
            aria-label="Execution inspector"
          >
            <Workflow />
            <b>Execution inspector</b>
          </button>
        </header>
        {error && (
          <div role="alert">
            {error}
            <button disabled={busy} onClick={reconnect}>
              Refresh
            </button>
          </div>
        )}
        {empty ? (
          <div className="start">
            <Welcome />
            {composer}
            <div className="prompts">
              {prompts.map(({ title, text, icon: Icon }) => (
                <button
                  key={title}
                  onClick={() => {
                    setDraft(text)
                    input.current?.focus()
                  }}
                >
                  <span>
                    <Icon />
                  </span>
                  <ArrowUpRight />
                  <b>{title}</b>
                  <small>{text}</small>
                </button>
              ))}
            </div>
            {turns.length > 0 && (
              <p className="hint">
                {turns.length} saved turns in Memory history. Full messages stay on this page.
              </p>
            )}
          </div>
        ) : (
          <>
            <div className="messages" aria-live="polite">
              {entries.map((entry, i) => (
                <Answer
                  key={i}
                  entry={entry}
                  repo={repo}
                  compact={prefs.sources === 'compact'}
                  inspect={() => inspect(entry)}
                />
              ))}
              {pending && (
                <article>
                  <div className="question">{pending}</div>
                  <div className="working" role="status">
                    <Activity /> Checking project evidence…
                  </div>
                </article>
              )}
              <div ref={end} />
            </div>
            <div className="dock">{composer}</div>
          </>
        )}
        <footer>Verify important details in the cited sources.</footer>
      </main>
      <dialog ref={dialog}>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            switchTo(String(new FormData(e.currentTarget).get('label')))
            e.currentTarget.reset()
          }}
        >
          <div className="dialogTitle">
            New or existing session
            <button type="button" aria-label="Cancel" onClick={() => dialog.current?.close()}>
              <X />
            </button>
          </div>
          <p>Use a new label or reopen a saved one. Labels don’t provide private access.</p>
          <input
            name="label"
            aria-label="Session label"
            placeholder="e.g. release-review"
            pattern="(?!\.{1,2}$)[a-zA-Z0-9_.\-]{1,64}"
            required
            maxLength={64}
          />
          <small>
            Up to 64 letters, numbers, dots, hyphens or underscores. Avoid single or double dots
            alone.
          </small>
          <button className="new">Open session</button>
        </form>
      </dialog>
      <dialog className="inspector" ref={inspector}>
        <div className="dialogTitle">
          <Workflow />
          Execution inspector
          <button aria-label="Close inspector" onClick={() => inspector.current?.close()}>
            <X />
          </button>
        </div>
        <Inspector entry={selection} />
      </dialog>
    </div>
  )
}

function App() {
  const [health, setHealth] = useState<Health>()
  const [status, setStatus] = useState('Connecting to the local API…')
  async function connect() {
    setStatus('Connecting to the local API…')
    try {
      const data = await api.health()
      if (data.status !== 'ok' || !data.repository)
        throw Error('Check your local API configuration.')
      setHealth(data)
      setStatus('')
    } catch (e) {
      setStatus((e as Error).message)
    }
  }
  useEffect(() => {
    void connect()
  }, [])
  return (
    <>
      {status && (
        <div className="banner" role="status">
          {status}
          {!status.startsWith('Connecting') && <button onClick={connect}>Retry</button>}
        </div>
      )}
      <Workspace
        key={health?.repository}
        health={health}
        online={!!health && !status}
        reconnect={connect}
      />
    </>
  )
}

createRoot(document.getElementById('root')!).render(<App />)
