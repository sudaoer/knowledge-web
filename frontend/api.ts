export class ApiError extends Error {
  constructor(public readonly status: number, public readonly detail: string) {
    super(detail);
    this.name = 'ApiError';
  }
}

export async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  const response = await fetch(url, { ...options, headers, credentials: 'same-origin' });
  if (!response.ok) {
    let detail = `请求失败（${response.status}）`;
    try {
      const payload = await response.json() as { detail?: unknown };
      if (typeof payload.detail === 'string') detail = payload.detail;
    } catch { /* 保留 HTTP 状态说明。 */ }
    if (response.status === 401) window.dispatchEvent(new CustomEvent('knowledge-auth-required'));
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return await response.json() as T;
}

export interface DocumentItem { path: string; title: string; readonly: boolean }
export interface Workspace {
  workspace_id: string;
  name: string;
  documents: DocumentItem[];
  templates: DocumentItem[];
}
export interface DocumentRecord {
  path: string;
  content: string;
  revision: string;
  readonly: boolean;
  metadata: Record<string, unknown>;
}
export interface PaperSummary {
  paper_id: string;
  title: string;
  title_zh?: string;
  creators: string[] | string;
  date: string;
  doi?: string;
  tags: string[];
  bundle_revision: string;
}
export interface PaperList { papers: PaperSummary[]; errors: { paper_id: string; message: string }[] }
export interface SearchResult {
  kind: 'document' | 'paper' | 'annotation';
  title: string;
  excerpt: string;
  path?: string;
  paper_id?: string;
  block_id?: string;
  annotation_id?: string;
}
export interface ResolveResult {
  kind: 'document' | 'paper' | 'annotation' | 'resource' | 'external' | 'missing' | 'denied' | 'directory' | 'model';
  path?: string;
  model_id?: string;
  paper_id?: string;
  language?: string;
  anchor?: string;
  annotation_id?: string;
  href?: string;
  message?: string;
}
export interface DirectoryEntry { name: string; path: string; is_dir: boolean }
