export type Health = { status: 'ok'; repository: string; mode: 'direct' | 'mcp' }
export type Turn = { intent: string; entities: string[] }
export type Preferences = { detail?: 'concise' | 'detailed'; sources?: 'compact' | 'full' }
export type Citation = {
  id: string
  url: string
  title: string
  origin: 'live' | 'snapshot'
  retrieved_at: string
  synced_at?: string
}
type Call = {
  call: number
  tool: string
  transport: string
  ms: number
  success: boolean
  error?: string
}
type Step = {
  node: string
  calls?: Call[]
  ms?: number
  planner_outcome?: string
  outcome?: string
  category?: string
  mode?: string
  citation_error?: string
  repair_failure?: string
  error?: string
  transport?: string
}
export type Result = {
  trace_id: string
  metrics: {
    guardrails: { stage: string; action: string; reason: string }[]
    agent_ms: number
    llm_calls: number
    input_tokens: number | null
    output_tokens: number | null
    tool_failures: number
    citation_validation: string
    repair: string
    fallback: string
  }
  answer: string
  resolved_question: string
  citations: Citation[]
  retrieval_count: number
  latency_ms: number
  trace: Step[]
}
export type Exchange = { question: string; result: Result }

export function githubLink(repo: string, url: string) {
  if (!/^[\w.-]+\/[\w.-]+$/.test(repo) || repo.split('/').some((part) => /^\.{1,2}$/.test(part)))
    return
  const root = 'https://github.com/' + repo.toLowerCase()
  if (!url.toLowerCase().startsWith(root + '/')) return
  const path = url.slice(root.length)
  if (/^\/(?:issues|pull|pulls|milestone|milestones)(?:\/\d+)?$/.test(path)) return url
}

const base = (import.meta.env?.VITE_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')
async function request<T>(path: string, method = 'GET', body?: object): Promise<T> {
  if (base !== '/api' && !/^http:\/\/(localhost|127\.0\.0\.1)(:\d{1,5})?$/.test(base))
    throw Error('Use /api or a local HTTP origin for VITE_API_URL and restart Vite.')
  let response: Response
  try {
    response = await fetch(base + path, {
      method,
      credentials: 'omit',
      redirect: 'error',
      cache: 'no-store',
      signal: AbortSignal.timeout(path === '/chat' ? 240000 : 12000),
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body && JSON.stringify(body),
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'TimeoutError')
      throw Error('Request timed out. Check session history before retrying.')
    throw Error('Cannot reach the API. Start FastAPI and check VITE_API_URL.')
  }
  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => null)
  if (!response.ok || !data)
    throw Error(
      typeof data?.detail === 'string'
        ? data.detail
        : 'Unexpected API response. Check FastAPI and retry.',
    )
  return data as T
}

export const api = {
  health: () => request<Health>('/health'),
  history: (label: string) => request<Turn[]>('/history/' + encodeURIComponent(label)),
  clear: (label: string) => request<void>('/history/' + encodeURIComponent(label), 'DELETE'),
  prefs: () => request<Preferences>('/preferences'),
  save: (key: keyof Preferences, value: string) =>
    value
      ? request<Preferences>('/preferences/' + key, 'PUT', { value })
      : request<void>('/preferences/' + key, 'DELETE').then(() => api.prefs()),
  chat: (session_id: string, question: string) =>
    request<Result>('/chat', 'POST', { session_id, question }),
}
