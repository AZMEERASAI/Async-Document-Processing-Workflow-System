"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  DocumentListItem,
  JobStatus,
  exportFinalizedUrl,
  fetchDocuments,
} from "@/lib/api";

export default function DashboardPage() {
  const [items, setItems] = useState<DocumentListItem[]>([]);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<JobStatus | "">("");
  const [sort, setSort] = useState("created_at_desc");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchDocuments({ q: q || undefined, status, sort });
      setItems(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [q, status, sort]);

  useEffect(() => {
    load();
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, [load]);

  return (
    <>
      <h1>Jobs &amp; documents</h1>

      <div className="panel">
        <div className="row">
          <div>
            <label htmlFor="q">Search filename</label>
            <br />
            <input
              id="q"
              type="text"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="contains…"
            />
          </div>
          <div>
            <label htmlFor="st">Status</label>
            <br />
            <select
              id="st"
              value={status}
              onChange={(e) => setStatus(e.target.value as JobStatus | "")}
            >
              <option value="">All</option>
              <option value="queued">Queued</option>
              <option value="processing">Processing</option>
              <option value="completed">Completed</option>
              <option value="failed">Failed</option>
            </select>
          </div>
          <div>
            <label htmlFor="sort">Sort</label>
            <br />
            <select id="sort" value={sort} onChange={(e) => setSort(e.target.value)}>
              <option value="created_at_desc">Newest first</option>
              <option value="created_at_asc">Oldest first</option>
              <option value="name_asc">Name A–Z</option>
              <option value="name_desc">Name Z–A</option>
            </select>
          </div>
          <div style={{ alignSelf: "flex-end" }}>
            <button type="button" onClick={() => load()}>
              Refresh
            </button>
          </div>
        </div>
        <div className="row">
          <a className="button secondary" href={exportFinalizedUrl("json")} target="_blank" rel="noreferrer">
            Export finalized JSON
          </a>
          <a className="button secondary" href={exportFinalizedUrl("csv")} target="_blank" rel="noreferrer">
            Export finalized CSV
          </a>
        </div>
        {error && <p className="error">{error}</p>}
      </div>

      <div className="panel">
        {loading && <p>Loading…</p>}
        {!loading && items.length === 0 && <p>No documents yet. <Link href="/upload">Upload files</Link>.</p>}
        {!loading && items.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>File</th>
                <th>Status</th>
                <th>Progress</th>
                <th>Finalized</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {items.map((d) => (
                <tr key={d.id}>
                  <td>{d.original_filename}</td>
                  <td>
                    <span className={`badge ${d.job.status}`}>{d.job.status}</span>
                  </td>
                  <td>
                    {d.job.progress_percent}%
                    <div className="progress-wrap">
                      <div
                        className="progress-bar"
                        style={{ width: `${d.job.progress_percent}%` }}
                      />
                    </div>
                  </td>
                  <td>{d.is_finalized ? "Yes" : "No"}</td>
                  <td>
                    <Link href={`/documents/${d.id}`}>Open</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
