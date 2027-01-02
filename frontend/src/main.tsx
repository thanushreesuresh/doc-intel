import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { api, errorMessage, type Answer, type Evidence, type Paper } from './api';
import { Source } from './Source';
import './style.css';

function App() {
  const [provider, setProvider] = useState('');
  useEffect(() => {
    const abort = new AbortController();
    api<{provider: string}>('health', {signal: abort.signal})
      .then(info => setProvider(info.provider))
      .catch(() => {});
    return () => abort.abort();
  }, []);
  const [papers, setPapers] = useState<Paper[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [question, setQuestion] = useState('');
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [source, setSource] = useState<Evidence | null>(null);
  const [job, setJob] = useState('');
  const [jobError, setJobError] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [failed, setFailed] = useState<{file: File; reason: string}[]>([]);
  const [uploadCount, setUploadCount] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const refresh = useCallback(async () => setPapers(await api<Paper[]>('documents')), []);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try { await refresh(); } catch (err) { if (active) setError(errorMessage(err)); }
      if (active) timer = setTimeout(poll, 1500);
    }
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, [refresh]);

  useEffect(() => {
    if (!job || jobError) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function watch() {
      try {
        const info = await api<{status: string; result_id: string; error: string}>('jobs/' + job);
        if (!active) return;
        if (info.status === 'failed') setJobError(info.error);
        else if (info.status === 'done') {
          const result = await api<Answer>('analyses/' + info.result_id);
          if (active) {
            setAnswer(result);
            setSource(result.claims[0]?.citations[0] ?? null);
            setJob('');
          }
        } else timer = setTimeout(watch, 400);
      } catch (err) { if (active) { setError(errorMessage(err)); setJob(''); } }
    }
    void watch();
    return () => { active = false; clearTimeout(timer); };
  }, [job, jobError]);

  async function upload(file: File) {
    setUploadCount(n => n + 1);
    setFailed(list => list.filter(item => item.file !== file));
    const data = new FormData(); data.append('file', file);
    try { await api('documents', {method: 'POST', body: data}); await refresh(); }
    catch (err) { setFailed(list => [...list, {file, reason: errorMessage(err)}]); }
    finally { setUploadCount(n => n - 1); }
  }
  function clearAnswer() { setAnswer(null); setSource(null); setJob(''); setJobError(''); }
  function toggle(id: string) {
    clearAnswer();
    setSelected(ids => ids.includes(id) ? ids.filter(v => v !== id) : [...ids, id]);
  }
  async function remove(p: Paper) {
    if (!window.confirm('Delete ' + p.filename + ' and its dependent answers?')) return;
    try {
      await api('documents/' + p.id, {method: 'DELETE'});
      if (selected.includes(p.version_id)) { clearAnswer(); setSelected(ids => ids.filter(v => v !== p.version_id)); }
      await refresh();
    } catch (err) { setError(errorMessage(err)); }
  }
  const ready = papers.filter(p => p.status === 'ready' && selected.includes(p.version_id));
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready.length || !question.trim() || sending) return;
    clearAnswer(); setSending(true); setError('');
    try {
      const result = await api<{job_id: string}>('analyses', {method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({kind: 'question', question, version_ids: ready.map(p => p.version_id)})});
      setJob(result.job_id);
    } catch (err) { setError(errorMessage(err)); }
    finally { setSending(false); }
  }
  async function retry(id: string) {
    try { await api('jobs/' + id + '/retry', {method: 'POST'}); setJobError(''); await refresh(); }
    catch (err) { setError(errorMessage(err)); }
  }
  return <><header>DocIntel</header>
    {error && <div role="alert" className="error">{error} <button onClick={() => setError('')}>Dismiss</button></div>}
    <main><aside className="library"><h2>Library</h2>
      <input ref={input} type="file" multiple accept=".pdf,application/pdf" aria-label="Select PDF files" hidden
        onChange={e => { Array.from(e.target.files || []).forEach(f => void upload(f)); e.target.value = ''; }} />
      <button className="primary upload" onClick={() => input.current?.click()}>Upload PDFs</button>
      {uploadCount > 0 && <p role="status">Uploading {uploadCount}…</p>}
      {failed.map(({file, reason}, index) => <p role="alert" key={index}>{file.name} · {reason} <button onClick={() => upload(file)}>Retry upload</button></p>)}
      {papers.length === 0 && <p className="hint">Upload research PDFs to begin.</p>}
      {papers.map(p => <div className="paper" key={p.id}>
        <label><input type="checkbox" disabled={p.status !== 'ready' || sending} checked={selected.includes(p.version_id)}
          onChange={() => toggle(p.version_id)} />{p.filename}</label>
        <small>{p.status} · {p.pages} {p.pages === 1 ? 'page' : 'pages'}</small>
        {p.warnings.map(w => <small key={w}>{w}</small>)}
        <div className="actions">{p.status === 'failed' && <><small>{p.error}</small><button onClick={() => retry(p.job_id)}>Retry indexing</button></>}
          <button aria-label={'Delete ' + p.filename} onClick={() => remove(p)}>Delete</button></div>
      </div>)}
    </aside>
    <section className="questions"><h1>Document questions</h1>
      <form onSubmit={submit}><label htmlFor="question">Question</label>
        <textarea id="question" maxLength={2000} rows={3} value={question} onChange={e => setQuestion(e.target.value)} />
        <div className="form-actions"><small>{ready.length ? ready.length + ' selected' : 'Select an indexed PDF'}</small>
          <button className="primary" disabled={!ready.length || !question.trim() || sending || (!!job && !jobError)}>Ask</button></div>
      </form>
      {provider === 'test' && <p className="adapter">Local test adapter · returns matching source passages.</p>}
      {provider === 'openai' && <p className="adapter">OpenAI · sends your question and selected passages for verification.</p>}
      {job && !jobError && <p role="status">Checking selected sources…</p>}
      {jobError && <p role="alert">{jobError} <button onClick={() => retry(job)}>Retry question</button></p>}
      {answer && <section aria-live="polite"><h2>Answer</h2><p className="hint">{answer.question}</p>
        {answer.claims.map((claim, i) => <div key={i}><p>{claim.text}</p>
          <small>{claim.citations.length === 1 ? 'Reference' : 'References'}</small>{claim.citations.map(c => <button className="citation" key={c.id} onClick={() => setSource(c)}>{c.filename}, PDF p. {c.page}</button>)}</div>)}
        {answer.gaps.length > 0 && <h3>Evidence gap</h3>}{answer.gaps.map((g, i) => <p key={i}>{g}</p>)}
        {answer.coverage.flatMap(c => c.warnings.map(w => <p className="hint" key={c.filename + w}>{c.filename} · {w}</p>))}
      </section>}
    </section><Source source={source}/></main></>;
}
createRoot(document.getElementById('root')!).render(<App/>);
