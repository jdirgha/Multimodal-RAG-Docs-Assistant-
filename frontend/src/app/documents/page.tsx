"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { UploadZone } from "@/components/UploadZone";
import { DocumentCard } from "@/components/DocumentCard";
import { DocumentPreviewModal } from "@/components/DocumentPreviewModal";
import { deleteDocument, getStatus, listDocuments, uploadDocument } from "@/lib/api";
import type { DocumentItem } from "@/lib/types";

export default function DocumentsPage() {
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewDoc, setPreviewDoc] = useState<DocumentItem | null>(null);

  const refresh = useCallback(async () => {
    try {
      const list = await listDocuments();
      setDocs(list);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load documents");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const processing = docs.filter((d) => d.status === "processing");
    if (!processing.length) return;
    const t = setInterval(async () => {
      let changed = false;
      for (const d of processing) {
        try {
          const s = await getStatus(d.id);
          if (s.status !== "processing") changed = true;
        } catch {
          /* ignore */
        }
      }
      if (changed) await refresh();
    }, 2000);
    return () => clearInterval(t);
  }, [docs, refresh]);

  const onUpload = async (files: File[]) => {
    setBusy(true);
    setError(null);
    try {
      for (const f of files) {
        await uploadDocument(f);
      }
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  };

  const onDelete = async (doc: DocumentItem) => {
    if (!confirm(`Delete ${doc.filename}?`)) return;
    setDocs((d) => d.filter((x) => x.id !== doc.id));
    await deleteDocument(doc.id);
  };

  return (
    <div className="relative overflow-hidden">
      <div className="mx-auto max-w-5xl px-4 pb-16 pt-10 sm:pt-14">
        {/* Hero: brand + one line + CTA (upload) */}
        <section className="relative mx-auto max-w-2xl text-center animate-rise">
          <p className="mb-4 inline-flex items-center gap-2 rounded-full border border-border/80 bg-white/50 px-3 py-1 text-[11px] font-semibold uppercase tracking-[0.2em] text-accent">
            Your private paper trail
          </p>
          <h1 className="font-display text-[2.6rem] leading-[1.05] tracking-tight text-ink sm:text-6xl">
            Document
            <span className="relative mx-2 inline-block">
              <span className="relative z-10">Assistant</span>
              <span
                aria-hidden
                className="absolute -bottom-1 left-0 right-0 h-3 rounded-sm bg-highlight/70 -rotate-1"
              />
            </span>
          </h1>
          <p className="mx-auto mt-5 max-w-md text-base leading-relaxed text-muted sm:text-lg">
            Drop messy PDFs and photos. Ask questions, get careful answers.
          </p>
        </section>

        <div className="mt-10 animate-rise" style={{ animationDelay: "80ms" }}>
          <UploadZone onUpload={onUpload} busy={busy} />
        </div>

        {error && (
          <p className="mx-auto mt-4 max-w-xl text-center text-sm text-danger">{error}</p>
        )}

        <section className="mx-auto mt-14 max-w-xl animate-rise" style={{ animationDelay: "140ms" }}>
          <div className="mb-4 flex items-end justify-between gap-3">
            <h2 className="font-display text-2xl tracking-tight text-ink">Your shelf</h2>
            <Link
              href="/chat"
              className="inline-flex min-h-touch items-center gap-1 text-sm font-semibold text-accent hover:text-accent-deep"
            >
              Ask away <ArrowUpRight className="h-4 w-4" />
            </Link>
          </div>

          {docs.some((d) => d.status === "processing") && (
            <p className="mb-3 text-xs text-muted">
              Reading your document — longer or scanned files can take a minute or two.
            </p>
          )}

          <div className="space-y-2">
            {docs.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-border/80 px-5 py-10 text-center text-sm text-muted">
                Insurance cards, bank PDFs, photographed receipts — they all live here.
              </div>
            ) : (
              docs.map((d, i) => (
                <div
                  key={d.id}
                  className="animate-rise"
                  style={{ animationDelay: `${160 + i * 60}ms` }}
                >
                  <DocumentCard
                    doc={d}
                    onOpen={() => setPreviewDoc(d)}
                    onDelete={() => void onDelete(d)}
                  />
                </div>
              ))
            )}
          </div>
        </section>
      </div>

      <DocumentPreviewModal doc={previewDoc} onClose={() => setPreviewDoc(null)} />
    </div>
  );
}
