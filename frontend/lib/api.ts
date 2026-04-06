export const API_BASE =
  typeof window !== "undefined"
    ? process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
    : process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export type JobStatus = "queued" | "processing" | "completed" | "failed";

export interface JobSummary {
  id: string;
  document_id: string;
  status: JobStatus;
  progress_percent: number;
  last_event: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentListItem {
  id: string;
  original_filename: string;
  content_type: string | null;
  size_bytes: number;
  is_finalized: boolean;
  finalized_at: string | null;
  created_at: string;
  job: JobSummary;
}

export interface DocumentDetail extends DocumentListItem {
  stored_filename: string;
  result_draft: Record<string, unknown> | null;
  result_final: Record<string, unknown> | null;
  updated_at: string;
}

export async function fetchDocuments(params: {
  q?: string;
  status?: JobStatus | "";
  sort?: string;
}): Promise<DocumentListItem[]> {
  const sp = new URLSearchParams();
  if (params.q) sp.set("q", params.q);
  if (params.status) sp.set("status", params.status);
  if (params.sort) sp.set("sort", params.sort);
  const res = await fetch(`${API_BASE}/api/documents?${sp.toString()}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function fetchDocument(id: string): Promise<DocumentDetail> {
  const res = await fetch(`${API_BASE}/api/documents/${id}`, { cache: "no-store" });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function uploadFiles(files: FileList | File[]): Promise<
  { document_id: string; job_id: string; status: JobStatus }[]
> {
  const fd = new FormData();
  const list = Array.from(files);
  list.forEach((f) => fd.append("files", f));
  const res = await fetch(`${API_BASE}/api/documents/upload`, {
    method: "POST",
    body: fd,
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function retryJob(jobId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}/retry`, { method: "POST" });
  if (!res.ok) throw new Error(await res.text());
}

export async function cancelJob(jobId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}/cancel`, { method: "POST" });
  if (!res.ok) throw new Error(await res.text());
}

export async function updateDraft(documentId: string, result_draft: Record<string, unknown>) {
  const res = await fetch(`${API_BASE}/api/documents/${documentId}/result`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ result_draft }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function finalizeDocument(documentId: string) {
  const res = await fetch(`${API_BASE}/api/documents/${documentId}/finalize`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export function exportFinalizedUrl(format: "json" | "csv") {
  return `${API_BASE}/api/export/finalized?format=${format}`;
}
