"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  API_BASE,
  DocumentDetail,
  cancelJob,
  fetchDocument,
  finalizeDocument,
  retryJob,
  updateDraft,
} from "@/lib/api";

type ProgressPayload = {
  event: string;
  job_id: string;
  document_id: string;
  progress_percent: number;
  message?: string | null;
  detail?: Record<string, unknown> | null;
};

export default function DocumentDetailPage() {
  const params = useParams();
  const id = params.id as string;

  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draftJson, setDraftJson] = useState("");
  const [events, setEvents] = useState<string[]>([]);
  const [livePercent, setLivePercent] = useState<number | null>(null);
  const [liveEvent, setLiveEvent] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const d = await fetchDocument(id);
      setDoc(d);
      setDraftJson(JSON.stringify(d.result_draft ?? {}, null, 2));
      setLivePercent(d.job.progress_percent);
      setLiveEvent(d.job.last_event);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load document");
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  const jobId = doc?.job.id;

  useEffect(() => {
    if (!jobId) return;
    const url = `${API_BASE}/api/jobs/${jobId}/progress/stream`;
    const es = new EventSource(url);

    es.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data) as ProgressPayload;
        setLivePercent(data.progress_percent);
        setLiveEvent(data.event);
        setEvents((prev) => {
          const line = `${data.event} (${data.progress_percent}%)${data.message ? ` — ${data.message}` : ""}`;
          if (prev[prev.length - 1] === line) return prev;
          return [...prev.slice(-80), line];
        });
        if (data.event === "job_completed" || data.event === "job_failed") {
          load();
        }
      } catch {
        /* ignore parse */
      }
    };

    es.onerror = () => {
      /* browser will retry */
    };

    return () => es.close();
  }, [jobId, load]);

  const statusClass = doc?.job.status ?? "queued";

  const canEdit = doc && !doc.is_finalized && doc.job.status === "completed";
  const canFinalize = canEdit && doc.result_draft;

  const title = useMemo(() => doc?.original_filename ?? "Document", [doc]);

  async function onSaveDraft() {
    if (!doc) return;
    try {
      const parsed = JSON.parse(draftJson) as Record<string, unknown>;
      await updateDraft(doc.id, parsed);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Invalid JSON or save failed");
    }
  }

  async function onFinalize() {
    if (!doc) return;
    try {
      await finalizeDocument(doc.id);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Finalize failed");
    }
  }

  async function onRetry() {
    if (!doc) return;
    try {
      await retryJob(doc.job.id);
      setEvents((p) => [...p, "retry requested"]);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Retry failed");
    }
  }

  async function onCancel() {
    if (!doc) return;
    try {
      await cancelJob(doc.job.id);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Cancel failed");
    }
  }

  if (error && !doc) {
    return (
      <>
        <p className="error">{error}</p>
        <Link href="/">Back</Link>
      </>
    );
  }

  if (!doc) {
    return <p>Loading…</p>;
  }

  return (
    <>
      <p>
        <Link href="/">← Dashboard</Link>
      </p>
      <h1>{title}</h1>

      {error && <p className="error">{error}</p>}

      <div className="panel">
        <div className="row">
          <span>
            Status: <span className={`badge ${statusClass}`}>{doc.job.status}</span>
          </span>
          <span style={{ color: "var(--muted)" }}>Job: {doc.job.id}</span>
        </div>
        <p style={{ margin: "0.25rem 0", color: "var(--muted)", fontSize: "0.875rem" }}>
          Live: {liveEvent ?? doc.job.last_event} — {livePercent ?? doc.job.progress_percent}%
        </p>
        <div className="progress-wrap">
          <div
            className="progress-bar"
            style={{ width: `${livePercent ?? doc.job.progress_percent}%` }}
          />
        </div>
        {doc.job.error_message && (
          <p className="error" style={{ marginTop: "0.75rem" }}>
            {doc.job.error_message}
          </p>
        )}
        <div className="row" style={{ marginTop: "0.75rem" }}>
          {doc.job.status === "failed" && (
            <button type="button" onClick={onRetry}>
              Retry job
            </button>
          )}
          {(doc.job.status === "queued" || doc.job.status === "processing") && (
            <button type="button" className="danger" onClick={onCancel}>
              Cancel job
            </button>
          )}
        </div>
      </div>

      <div className="panel">
        <h2 style={{ fontSize: "1rem", marginTop: 0 }}>Progress log (Redis → SSE)</h2>
        <div className="event-log">
          {events.length === 0 && <span style={{ color: "var(--muted)" }}>Waiting for events…</span>}
          {events.map((line, i) => (
            <div key={i}>{line}</div>
          ))}
        </div>
      </div>

      <div className="panel">
        <h2 style={{ fontSize: "1rem", marginTop: 0 }}>Extracted result (draft JSON)</h2>
        {!canEdit && (
          <p style={{ color: "var(--muted)" }}>
            {doc.is_finalized
              ? "Finalized — edits locked."
              : "Editing unlocks when processing completes."}
          </p>
        )}
        <textarea
          value={draftJson}
          onChange={(e) => setDraftJson(e.target.value)}
          disabled={!canEdit}
        />
        <div className="row">
          <button type="button" disabled={!canEdit} onClick={onSaveDraft}>
            Save draft
          </button>
          <button type="button" disabled={!canFinalize} onClick={onFinalize}>
            Finalize
          </button>
        </div>
        {doc.is_finalized && doc.result_final && (
          <div style={{ marginTop: "1rem" }}>
            <h3 style={{ fontSize: "0.9rem", color: "var(--muted)" }}>Final snapshot</h3>
            <pre
              style={{
                background: "var(--bg)",
                padding: "0.75rem",
                borderRadius: 6,
                overflow: "auto",
                fontSize: "0.8rem",
              }}
            >
              {JSON.stringify(doc.result_final, null, 2)}
            </pre>
          </div>
        )}
      </div>
    </>
  );
}
