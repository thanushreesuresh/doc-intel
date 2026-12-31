export interface Paper {
  id: string; version_id: string; job_id: string; filename: string; pages: number;
  status: 'queued' | 'running' | 'ready' | 'failed'; warnings: string[]; error: string | null;
}
export interface Evidence {
  id: string; version_id: string; filename: string; page: number; section: string; text: string; region?: [number, number, number, number] | null;
}
export interface Answer {
  status: 'answered' | 'partial' | 'insufficient_evidence'; question: string;
  claims: { text: string; citations: Evidence[] }[]; gaps: string[];
  coverage: { filename: string; warnings: string[] }[];
}
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch('/api/' + path, init);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : 'Request failed (' + res.status + ').');
  }
  return res.status === 204 ? undefined as T : res.json();
}
export const errorMessage = (err: unknown) => err instanceof Error ? err.message : 'Request failed.';

