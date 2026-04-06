"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { uploadFiles } from "@/lib/api";

export default function UploadPage() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    const form = e.currentTarget;
    const input = form.elements.namedItem("files") as HTMLInputElement;
    if (!input.files?.length) {
      setError("Choose one or more files.");
      return;
    }
    setBusy(true);
    try {
      const res = await uploadFiles(input.files);
      setMessage(`Uploaded ${res.length} file(s). Redirecting to the first document…`);
      if (res[0]?.document_id) {
        setTimeout(() => router.push(`/documents/${res[0].document_id}`), 800);
      } else {
        router.push("/");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>Upload documents</h1>
      <div className="panel">
        <p style={{ color: "var(--muted)", marginTop: 0 }}>
          Each file creates a row in PostgreSQL and a Celery job. Processing runs in a worker (not in this
          request).
        </p>
        <form onSubmit={onSubmit}>
          <input type="file" name="files" multiple required />
          <div className="row" style={{ marginTop: "1rem" }}>
            <button type="submit" disabled={busy}>
              {busy ? "Uploading…" : "Upload"}
            </button>
          </div>
        </form>
        {message && <p>{message}</p>}
        {error && <p className="error">{error}</p>}
      </div>
    </>
  );
}
