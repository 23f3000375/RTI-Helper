import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from './api.js'

const STEPS = ['Describe', 'Questions', 'Authority', 'Letter', 'Track & Appeal']
const today = () => new Date().toISOString().slice(0, 10)
const longDate = (iso) => new Date(iso + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' })
const EXAMPLES = [
  'The road outside my house has been broken for 8 months and the corporation has not repaired it',
  'My PF claim has been pending for 3 months with no reply',
  'मेरा आयकर रिफंड 4 महीने से अटका हुआ है (ITR refund pending)',
  'எங்கள் பகுதியில் குடிநீர் குழாய் உடைந்து 2 மாதமாக சரி செய்யவில்லை',
]
const APPEAL_PRESETS = [
  ['no_reply', '30 days passed with no reply from PIO'],
  ['incomplete_or_evasive', 'Reply skipped specific questions / gave vague link'],
  ['section_8_rejection', 'Rejected citing Section 8 exemption without justification'],
  ['unreasonable_fee', 'Demanded excessive photocopying / search fee'],
  ['wrongful_transfer_refusal', 'Returned saying not our department instead of Sec 6(3) transfer'],
]

function fillLetter(text, a) {
  const swap = (t, key, val) => (val ? t.split(key).join(val) : t)
  let t = text
  t = swap(t, '[Applicant name]', a.name)
  t = swap(t, '[Applicant address]', a.address)
  t = swap(t, '[Mobile / email]', a.contact)
  t = swap(t, '[Place]', a.place)
  t = swap(t, '[Date]', a.date ? longDate(a.date) : '')
  if (a.payment) t = t.replace(/\[Payment details[^\]]*\]/g, a.payment)
  return t
}

function Paper({ text }) {
  const parts = text.split(/(\[[^\]]+\])/g)
  return (
    <article className="paper" aria-label="Letter preview">
      <div className="paper-body">
        {parts.map((p, i) => (/^\[[^\]]+\]$/.test(p) ? <mark key={i}>{p}</mark> : <span key={i}>{p}</span>))}
      </div>
    </article>
  )
}

export default function App() {
  const [stage, setStage] = useState(0)
  const [view, setView] = useState('work')
  const [text, setText] = useState('')
  const [state, setState] = useState('tamil_nadu')
  const [playbooks, setPlaybooks] = useState([])
  const [server, setServer] = useState({ ready: false, ai: false, aiConfigured: false })
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [analysis, setAnalysis] = useState(null)
  const [topic, setTopic] = useState('')
  const [questions, setQuestions] = useState([])
  const [choice, setChoice] = useState(null)
  const [candidates, setCandidates] = useState([])
  const [authorityId, setAuthorityId] = useState(null)
  const [bpl, setBpl] = useState(false)
  const [urgent, setUrgent] = useState(false)
  const [draft, setDraft] = useState(null)
  const [applicant, setApplicant] = useState({ name: '', address: '', contact: '', place: '', date: today(), payment: '' })
  const [filedOn, setFiledOn] = useState(today())
  const [apio, setApio] = useState(false)
  const [dl, setDl] = useState(null)
  const [outcomeNote, setOutcomeNote] = useState('')
  const [rtiRef, setRtiRef] = useState('')
  const [appealResult, setAppealResult] = useState(null)
  const [cases, setCases] = useState(() => { try { return JSON.parse(localStorage.getItem('rti-cases') || '[]') } catch { return [] } })
  const reqId = useRef(0)

  useEffect(() => {
    let alive = true
    ;(async () => {
      for (let i = 0; i < 8 && alive; i++) {
        try {
          const s = await api.status()
          setServer({ ready: true, ai: s.ai_available, aiConfigured: s.ai_configured })
          setPlaybooks(await api.playbooks())
          return
        } catch { await new Promise(r => setTimeout(r, 4000)) }
      }
      if (alive) setError('The server is not responding. Try again in a minute.')
    })()
    return () => { alive = false }
  }, [])

  useEffect(() => {
    if (stage < 1) return
    const id = ++reqId.current
    const t = setTimeout(async () => {
      try {
        const r = await api.draft({ topic, questions, authority_id: authorityId, bpl, life_or_liberty: urgent })
        if (id === reqId.current) setDraft(r)
      } catch (e) { if (id === reqId.current) setError(e.message) }
    }, 350)
    return () => clearTimeout(t)
  }, [stage, topic, questions, authorityId, bpl, urgent])

  const activeDocText = stage === 4 && appealResult ? appealResult.appeal_draft.body_text : (draft ? draft.draft.body_text : '')
  const letter = useMemo(() => (activeDocText ? fillLetter(activeDocText, applicant) : ''), [activeDocText, applicant])
  const hardFails = draft ? draft.validation.checks.filter(c => !c.passed && c.severity === 'hard') : []
  const softFails = draft ? draft.validation.checks.filter(c => !c.passed && c.severity === 'soft') : []

  const run = async (label, fn) => {
    setBusy(label); setError('')
    try { await fn() } catch (e) { setError(e.message) } finally { setBusy('') }
  }

  const analyze = (playbookId) => run('Reading your problem', async () => {
    const a = await api.analyze(text, state, playbookId)
    setAnalysis(a); setTopic(a.reframe.topic)
    setQuestions(a.reframe.requests.map(r => r.question))
    setAuthorityId(null); setChoice(null); setAppealResult(null); setStage(1); setView('work')
  })

  const pickAuthority = () => run('Finding the right office', async () => {
    const r = await api.route(analysis.facts, { ...analysis.reframe, topic, requests: questions.map(q => ({ question: q })) }, state, analysis.playbook_id)
    setChoice(r.choice); setCandidates(r.candidates)
    if (r.choice.authority_id !== 'UNSURE') setAuthorityId(r.choice.authority_id)
    setStage(2)
  })

  const fixWithAi = () => run('Rewriting with AI', async () => {
    const r = await api.draft({ topic, questions, authority_id: authorityId, bpl, life_or_liberty: urgent, allow_llm_fix: true })
    setDraft(r); setQuestions(r.questions)
  })

  const download = (blob, name) => {
    const url = URL.createObjectURL(blob); const a = document.createElement('a')
    a.href = url; a.download = name; a.click(); URL.revokeObjectURL(url)
  }

  const computeDeadlines = () => run('Counting days', async () => {
    const r = await api.deadlines({ filed_on: filedOn, via_apio: apio, life_or_liberty: urgent, title: topic || 'RTI application' })
    setDl(r)
    const entry = { id: Date.now(), topic, questions, authorityId, due: r.deadlines.reply_due, appealBy: r.deadlines.first_appeal_by }
    const next = [entry, ...cases.filter(c => c.topic !== topic)].slice(0, 20)
    setCases(next); localStorage.setItem('rti-cases', JSON.stringify(next))
  })

  const generateAppeal = (explicitCode = null, noteOverride = null) => run('Drafting Section 19(1) First Appeal', async () => {
    const desc = noteOverride !== null ? noteOverride : outcomeNote
    const r = await api.appeal({
      topic: topic || 'Request for records',
      authority_id: authorityId,
      filed_on: filedOn,
      via_apio: apio,
      life_or_liberty: urgent,
      outcome_description: desc,
      explicit_outcome: explicitCode,
      rti_ref: rtiRef || '[Original RTI Registration / Postal Receipt No.]',
    })
    setAppealResult(r)
    setDl({ deadlines: r.deadlines, ics: dl ? dl.ics : '' })
  })

  const anyLetter = stage >= 1
  const setQ = (i, v) => setQuestions(qs => qs.map((q, j) => (j === i ? v : q)))

  return (
    <div className="app">
      <header className="top">
        <div className="brand">RTI-Helper</div>
        <ol className="steps" aria-label="Progress">
          {STEPS.map((s, i) => (
            <li key={s} className={i === stage ? 'on' : i < stage ? 'done' : ''}>
              <button disabled={i > stage || !anyLetter && i > 0} onClick={() => setStage(i)}>{i + 1} {s}</button>
            </li>
          ))}
        </ol>
      </header>
      <div className="banner" role="note">Not legal advice. Fees and formats differ by state; verify portal rules before filing.</div>

      {anyLetter && (
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={view === 'work'} onClick={() => setView('work')}>Steps</button>
          <button role="tab" aria-selected={view === 'letter'} onClick={() => setView('letter')}>Letter</button>
        </div>
      )}

      <main className={`layout ${anyLetter ? 'split' : ''}`}>
        <section className={`work ${view === 'letter' && anyLetter ? 'hide-m' : ''}`}>
          {!server.ready && !error && <p className="note">Waking up the server. This can take up to a minute on the free host.</p>}
          {error && <p className="error" role="alert">{error}</p>}
          {busy && <p className="busy" aria-live="polite">{busy}…</p>}
          {server.ready && !server.ai && (
            <p className="note">
              {server.aiConfigured
                ? 'AI is temporarily unavailable or its daily limit has been reached. Continue with reviewed templates or manual questions.'
                : 'Zero-key mode active: hybrid retrieval, reviewed templates, 12-rule validation, First Appeal drafter, DOCX and PDF work without any AI key.'}
            </p>
          )}

          {stage === 0 && (
            <div className="step">
              <h1>Describe the problem. Get a validated RTI application &amp; appeal tracker.</h1>
              <p className="lede">Write in English, Hindi or Tamil. Leave out your name and ID numbers; personal identifiers are auto-redacted and added locally in your browser.</p>
              <label htmlFor="problem">What is the problem?</label>
              <textarea id="problem" rows={5} maxLength={2000} value={text} onChange={e => setText(e.target.value)}
                placeholder="Example: the road outside my house has been broken for 8 months" />
              <div className="chips">{EXAMPLES.map(e => <button key={e} className="chip" onClick={() => setText(e)}>{e}</button>)}</div>
              <label htmlFor="state">Applicant state / jurisdiction</label>
              <select id="state" value={state} onChange={e => setState(e.target.value)}>
                <option value="tamil_nadu">Tamil Nadu (State + Central bodies)</option>
                <option value="karnataka">Karnataka (Verified state fee + Central bodies)</option>
                <option value="maharashtra">Maharashtra (Verified state fee + Central bodies)</option>
                <option value="delhi">Delhi GNCTD (Verified state fee + Central bodies)</option>
                <option value="other">Other state (Central bodies + statutory template)</option>
              </select>
              <button className="primary" disabled={!server.ready || !!busy || text.trim().length < 5} onClick={() => analyze(null)}>Draft my questions</button>
              {playbooks.length > 0 && (<>
                <h2>Or start from a reviewed problem playbook</h2>
                <div className="chips">{playbooks.map(p => <button key={p.id} className="chip" disabled={!!busy} onClick={() => analyze(p.id)}>{p.title}</button>)}</div>
              </>)}
              {cases.length > 0 && (<>
                <h2>Saved on this device</h2>
                <ul className="cases">{cases.map(c => (
                  <li key={c.id}><span>{c.topic}</span><span className="due">Reply due {longDate(c.due)}</span></li>))}</ul>
              </>)}
            </div>
          )}

          {stage === 1 && analysis && (
            <div className="step">
              <h1>Check the questions</h1>
              {analysis.degraded && <p className="note">{analysis.degraded_reason}</p>}
              {analysis.mode === 'playbook' && <p className="note">Matched a reviewed statutory playbook (0 LLM calls). Fill in any [square bracket] details.</p>}
              {analysis.reframe.is_rti_suitable === false && <p className="error">{analysis.reframe.reason_if_not} {analysis.reframe.suggested_alternative}</p>}
              {analysis.clarifying.length > 0 && <p className="note">It would help to add: {analysis.clarifying.join(' ')}</p>}
              <label htmlFor="topic">Subject of the application</label>
              <input id="topic" value={topic} onChange={e => setTopic(e.target.value)} />
              <h2>Questions for the officer</h2>
              <p className="hint">Ask for existing records (files, orders, registers, reports). Keep one department per RTI application.</p>
              {questions.map((q, i) => (
                <div className="q" key={i}>
                  <textarea aria-label={`Question ${i + 1}`} rows={3} value={q} onChange={e => setQ(i, e.target.value)} />
                  <button className="quiet" onClick={() => setQuestions(qs => qs.filter((_, j) => j !== i))}>Remove</button>
                </div>
              ))}
              <button className="quiet" disabled={questions.length >= 7} onClick={() => setQuestions(qs => [...qs, ''])}>Add a question</button>
              <label className="check"><input type="checkbox" checked={bpl} onChange={e => setBpl(e.target.checked)} /> Below Poverty Line (fee exempt under Section 7(5) with proof)</label>
              <label className="check"><input type="checkbox" checked={urgent} onChange={e => setUrgent(e.target.checked)} /> Concerns life or personal liberty (48-hour reply under Section 7(1) proviso)</label>
              <button className="primary" disabled={!!busy || questions.filter(q => q.trim()).length < 3} onClick={pickAuthority}>Find the right office</button>
            </div>
          )}

          {stage === 2 && choice && (
            <div className="step">
              <h1>Who gets this application</h1>
              <p className="lede">{choice.authority_id === 'UNSURE' ? choice.why : `${choice.why} (confidence ${Math.round(choice.confidence * 100)}%).`}</p>
              <div className="radios" role="radiogroup" aria-label="Public authority">
                {candidates.map(c => (
                  <label key={c.id} className={`opt ${authorityId === c.id ? 'sel' : ''}`}>
                    <input type="radio" name="auth" checked={authorityId === c.id} onChange={() => setAuthorityId(c.id)} />
                    <span>
                      <strong>{c.name}</strong>
                      <small>{c.verified ? 'Verified HQ & Portal' : 'Confirm address on official website'}{c.address ? ` — ${c.address}` : ''}{c.notes ? ` (${c.notes})` : ''}</small>
                    </span>
                  </label>
                ))}
              </div>
              <button className="quiet" onClick={() => setAuthorityId(null)}>Continue without choosing</button>
              <button className="primary" onClick={() => { setStage(3); setView('letter') }}>Prepare the letter</button>
            </div>
          )}

          {stage === 3 && draft && (
            <div className="step">
              <h1>Finish and download</h1>
              <fieldset>
                <legend>Your details (merged locally in this browser)</legend>
                {[['name', 'Full name'], ['address', 'Postal address'], ['contact', 'Mobile or email'], ['place', 'Place']].map(([k, label]) => (
                  <div key={k}><label htmlFor={k}>{label}</label><input id={k} value={applicant[k]} onChange={e => setApplicant(a => ({ ...a, [k]: e.target.value }))} /></div>))}
                <label htmlFor="date">Date</label>
                <input id="date" type="date" value={applicant.date} onChange={e => setApplicant(a => ({ ...a, date: e.target.value }))} />
                <label htmlFor="pay">Fee payment details</label>
                <input id="pay" placeholder="e.g. RTI Online Ref / Court-fee stamp / IPO No." value={applicant.payment} onChange={e => setApplicant(a => ({ ...a, payment: e.target.value }))} />
              </fieldset>
              <p className="hint">{draft.fee.payment}</p>
              <h2>12-Rule Statutory &amp; Single-Subject Checks</h2>
              <ul className="checks">
                {draft.validation.checks.map(c => (
                  <li key={c.rule} className={c.passed ? 'ok' : c.severity === 'hard' ? 'bad' : 'warn'}>
                    <span>{c.passed ? 'Passed' : c.severity === 'hard' ? 'Fix' : 'Review'}</span> {c.rule}{!c.passed && c.detail ? `: ${c.detail}` : ''}
                  </li>))}
              </ul>
              {draft.notes.length > 0 && <p className="hint">{draft.notes.join('. ')}.</p>}
              {hardFails.length > 0 && server.ai && <button className="quiet" disabled={!!busy} onClick={fixWithAi}>Fix with AI</button>}
              <div className="actions">
                <button className="primary" disabled={hardFails.length > 0 || !!busy}
                  onClick={() => run('Building the Word file', async () => download(await api.docx(letter), 'rti-application.docx'))}>Download Word (.docx)</button>
                <button className="quiet" disabled={hardFails.length > 0} onClick={() => window.print()}>Save final letter as PDF</button>
              </div>
              {softFails.length > 0 && <p className="hint">Amber items are soft warnings—review them before filing.</p>}
              <button className="primary" onClick={() => setStage(4)}>Track deadline or draft First Appeal</button>
            </div>
          )}

          {stage === 4 && (
            <div className="step">
              <h1>Track Deadlines &amp; Section 19(1) First Appeal</h1>
              <label htmlFor="filed">Date you filed the original RTI</label>
              <input id="filed" type="date" value={filedOn} onChange={e => setFiledOn(e.target.value)} />
              <label className="check"><input type="checkbox" checked={apio} onChange={e => setApio(e.target.checked)} /> Submitted via Assistant PIO (adds 5 days under Section 5(2))</label>
              <button className="primary" disabled={!!busy} onClick={computeDeadlines}>Compute statutory dates</button>
              {dl && (
                <div className="dates">
                  <div className="stamp"><small>Section 7(1) Reply Due</small><strong>{longDate(dl.deadlines.reply_due)}</strong></div>
                  <div className="stamp calm"><small>Section 19(1) First Appeal Cutoff</small><strong>{longDate(dl.deadlines.first_appeal_by)}</strong></div>
                  {dl.ics && <button className="quiet" onClick={() => download(new Blob([dl.ics], { type: 'text/calendar' }), 'rti-deadlines.ics')}>Download .ics calendar reminders</button>}
                </div>
              )}

              <h2>Post-Filing Outcome Classifier &amp; First Appeal Drafter</h2>
              <p className="hint">No reply after 30 days, or got an incomplete/exempted reply? Classify the PIO outcome and generate a Section 19(1) First Appeal:</p>
              <label htmlFor="rtiref">Original RTI Registration / Postal Receipt No.</label>
              <input id="rtiref" placeholder="e.g. EPFOG/R/2026/50192" value={rtiRef} onChange={e => setRtiRef(e.target.value)} />
              <label htmlFor="outcome">What happened with your RTI?</label>
              <textarea id="outcome" rows={3} value={outcomeNote} onChange={e => setOutcomeNote(e.target.value)}
                placeholder="Example: 35 days have passed and the PIO has given no reply at all." />
              <div className="chips">
                {APPEAL_PRESETS.map(([code, label]) => (
                  <button key={code} className="chip" disabled={!!busy} onClick={() => { setOutcomeNote(label); generateAppeal(code, label) }}>{label}</button>
                ))}
              </div>
              <button className="primary" disabled={!!busy} onClick={() => generateAppeal(null, null)}>Classify outcome &amp; draft First Appeal</button>

              {appealResult && (
                <div style={{ marginTop: '16px' }}>
                  <p className="note">
                    <strong>Classified Ground:</strong> {appealResult.classification.ground_heading} (Sections {appealResult.classification.statutory_sections.join(', ')})
                  </p>
                  <div className="actions">
                    <button className="primary" onClick={() => run('Building First Appeal DOCX', async () => download(await api.docx(letter), 'rti-first-appeal-sec19.docx'))}>Download Appeal (.docx)</button>
                    <button className="quiet" onClick={() => window.print()}>Print / Save Appeal as PDF</button>
                  </div>
                </div>
              )}
            </div>
          )}
        </section>

        {anyLetter && (
          <aside className={`desk ${view === 'work' ? 'hide-m' : ''}`}>
            {letter ? <Paper text={letter} /> : <p className="note">Building the document…</p>}
          </aside>
        )}
      </main>
      <footer>Privacy-first civic architecture: phone numbers, emails, PAN and 12-digit IDs are redacted automatically before any optional LLM call. Zero server database.</footer>
    </div>
  )
}
