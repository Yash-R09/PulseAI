import {
  Activity,
  CheckCircle2,
  CircleX,
  ArrowUpRight,
  Workflow,
  Clock3,
  Layers,
  CornerDownRight,
} from 'lucide-react'
import { githubLink, type Exchange } from './api'

const duration = (ms: number) => (ms < 1000 ? ms + ' ms' : (ms / 1000).toFixed(2) + ' s')
const stamp = (iso: string) => new Date(iso).toLocaleString()
const label = (value: string) => value.replaceAll('_', ' ')

export function Answer({
  entry,
  repo,
  inspect,
  compact,
}: {
  entry: Exchange
  repo: string
  inspect: () => void
  compact: boolean
}) {
  const { question, result } = entry
  const link = (id: string) => {
    const row = result.citations.find((c) => c.id === id)
    return row && githubLink(repo, row.url)
  }
  return (
    <article>
      <div className="question">{question}</div>
      {question !== result.resolved_question && (
        <div className="resolved">
          <CornerDownRight /> Resolved to {result.resolved_question}
        </div>
      )}
      <div className="answerBrand">
        <span className="logo">
          <Activity />
        </span>{' '}
        PulseAI
      </div>
      <div className="answer">
        {result.answer.split(/(\[S\d+\])/g).map((part, i) => {
          const href = /^\[S\d+\]$/.test(part) && link(part.slice(1, -1))
          return href ? (
            <a key={i} className="ref" href={href} target="_blank" rel="noopener noreferrer">
              {part}
            </a>
          ) : (
            part
          )
        })}
      </div>
      {result.citations.length > 0 && (
        <details open={!compact} className="sources">
          <summary>Sources ({result.citations.length})</summary>
          {result.citations.map((c) => {
            const href = link(c.id)
            return (
              <div className="source" key={c.id}>
                <span className={'tag ' + c.origin}>{c.origin}</span>
                {href ? (
                  <a href={href} target="_blank" rel="noopener noreferrer">
                    [{c.id}] {c.title} <ArrowUpRight />
                  </a>
                ) : (
                  <span>
                    [{c.id}] {c.title} (link unavailable)
                  </span>
                )}
                <small>
                  Retrieved {stamp(c.retrieved_at)}
                  {c.synced_at && ' · Synced ' + stamp(c.synced_at)}
                </small>
              </div>
            )
          })}
        </details>
      )}
      <button className="run" onClick={inspect}>
        <Workflow /> Inspect run · {result.retrieval_count} reads · {duration(result.latency_ms)}
      </button>
    </article>
  )
}

export function Inspector({ entry }: { entry?: Exchange }) {
  if (!entry)
    return (
      <div className="blank">
        <Workflow />
        <h3>No runs yet</h3>Ask a question to see the graph steps, tools and timings here.
      </div>
    )
  const r = entry.result
  const m = r.metrics
  return (
    <>
      <p className="inspected">{entry.question}</p>
      <div className="metrics">
        <div>
          <Clock3 /> Total latency<strong>{duration(r.latency_ms)}</strong>
        </div>
        <div>
          <Layers /> Retrievals<strong>{r.retrieval_count}</strong>
        </div>
      </div>
      {m && (
        <>
          <h4>Guardrails</h4>
          {m.guardrails?.map(({ stage, action, reason }) => (
            <div className="step" key={stage + reason}>
              <b>{stage} · {action}</b>
              <small>{label(reason)}</small>
            </div>
          ))}
          <small>Trace ID <code>{r.trace_id}</code></small>
          <div className="metrics">
            <div>Gemini calls<strong>{m.llm_calls}</strong></div>
            <div>Tool failures<strong>{m.tool_failures}</strong></div>
            <div>Input tokens<strong>{m.input_tokens ?? 'Unknown'}</strong></div>
            <div>Output tokens<strong>{m.output_tokens ?? 'Unknown'}</strong></div>
          </div>
          <p>Agent {duration(m.agent_ms)} · Citations {label(m.citation_validation)}<br />
            Repair {label(m.repair)} · Fallback {label(m.fallback)}</p>
        </>
      )}
      <h4>Graph execution</h4>
      {r.trace.map((step, i) => {
        const errors = [step.error, step.category, step.citation_error, step.repair_failure].filter(
          Boolean,
        )
        return (
          <div className="step" key={i}>
            <div>
              <b>
                {i + 1}. {label(step.node)}
              </b>
              <small>{step.ms != null && duration(step.ms)}</small>
            </div>
            <small>
              {[step.planner_outcome && 'Planner: ' + step.planner_outcome, step.outcome, step.mode && 'Generation: ' + step.mode, step.transport]
                .filter(Boolean)
                .map((x) => label(x!))
                .join(' · ')}
            </small>
            {errors.length > 0 && <small className="failure">{label(errors.join(' · '))}</small>}
            {step.calls?.map((call) => (
              <section key={call.call}>
                <code>{call.tool}</code>
                <div className={call.success ? 'success' : 'failure'}>
                  {call.success ? <CheckCircle2 /> : <CircleX />}
                  {call.success ? 'Success' : 'Failed'} · {call.transport.toUpperCase()} ·{' '}
                  {duration(call.ms)}
                </div>
                {call.error && <small className="failure">{label(call.error)}</small>}
              </section>
            ))}
          </div>
        )
      })}
    </>
  )
}
