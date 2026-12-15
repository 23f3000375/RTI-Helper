const BASE = import.meta.env.VITE_API_BASE || ''

async function call(path, body, method = 'POST') {
  const res = await fetch(BASE + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  if (res.status === 429) throw new Error('Too many requests from this network. Please wait a few minutes and try again.')
  if (!res.ok) throw new Error('Something went wrong on the server. Please try again.')
  return res
}

export const api = {
  status: () => call('/api/status', null, 'GET').then(r => r.json()),
  playbooks: () => call('/api/playbooks', null, 'GET').then(r => r.json()),
  analyze: (text, state, playbook_id) => call('/api/analyze', { text, state, playbook_id }).then(r => r.json()),
  route: (facts, reframe, state, playbook_id) => call('/api/route', { facts, reframe, state, playbook_id }).then(r => r.json()),
  draft: (b) => call('/api/draft', b).then(r => r.json()),
  deadlines: (b) => call('/api/deadlines', b).then(r => r.json()),
  appeal: (b) => call('/api/appeal', b).then(r => r.json()),
  docx: (text) => call('/api/export/docx', { text }).then(r => r.blob()),
}
