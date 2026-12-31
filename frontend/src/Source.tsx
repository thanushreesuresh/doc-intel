import { useEffect, useRef, useState } from 'react';
import type { PDFDocumentLoadingTask } from 'pdfjs-dist';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import type { Evidence } from './api';


export function Source({ source }: { source: Evidence | null }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [state, setState] = useState('loading');
  useEffect(() => {
    if (!source) return;
    let task: PDFDocumentLoadingTask | undefined;
    let active = true;
    setState('loading');
    async function render() {
      const { getDocument, GlobalWorkerOptions } = await import('pdfjs-dist');
      if (!active) return;
      GlobalWorkerOptions.workerSrc = workerUrl;
      task = getDocument({ url: '/api/versions/' + source!.version_id + '/file', useSystemFonts: true });
      const pdf = await task.promise;
      const page = await pdf.getPage(source!.page);
      if (!active || !canvas.current) return;
      const viewport = page.getViewport({ scale: 1.6 });
      canvas.current.width = viewport.width;
      canvas.current.height = viewport.height;
      await page.render({ canvas: canvas.current, viewport }).promise;
      if (active) setState('ready');
    }
    render().catch(() => { if (active) setState('failed'); });
    return () => { active = false; void task?.destroy(); };
  }, [source]);
  return <aside className="source"><h2>Source</h2>
    {source ? <>
      <div className="source-meta"><strong>{source.filename}</strong><span>PDF page {source.page}</span></div>
      <h3>Passage</h3><blockquote>{source.text}</blockquote>
      <h3>Original paper</h3>
      {state === 'loading' && <p role="status">Opening page…</p>}
      {state === 'failed' && <p role="alert">The PDF page could not be displayed.</p>}
      <div className="pdf-page"><canvas ref={canvas} data-state={state} aria-label={'Original PDF page ' + source.page} />
        {state === 'ready' && source.region && <span aria-label="Cited region" className="region" style={{
          left: 100*source.region[0] + '%', top: 100*source.region[1] + '%',
          width: 100*(source.region[2]-source.region[0]) + '%', height: 100*(source.region[3]-source.region[1]) + '%'
        }} />}
      </div>
      <a href={'/api/versions/' + source.version_id + '/file#page=' + source.page} target="_blank" rel="noreferrer">Open original PDF</a>
    </> : <p className="hint">Choose a citation to inspect its passage and PDF page.</p>}
  </aside>;
}

