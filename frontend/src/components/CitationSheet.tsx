"use client";

import { X } from "lucide-react";
import { fileUrl } from "@/lib/api";
import type { Citation } from "@/lib/types";

type Props = {
  citation: Citation | null;
  onClose: () => void;
};

export function CitationSheet({ citation, onClose }: Props) {
  if (!citation) return null;

  return (
    <>
      <div
        className="fixed inset-0 z-40 bg-black/30 md:bg-transparent"
        onClick={onClose}
        aria-hidden
      />
      <aside
        className="fixed inset-x-0 bottom-0 z-50 max-h-[70vh] overflow-y-auto rounded-t-2xl border border-border bg-surface p-4 shadow-xl md:inset-y-16 md:right-4 md:left-auto md:bottom-auto md:w-96 md:rounded-xl md:max-h-[calc(100dvh-5rem)]"
        role="dialog"
        aria-label="Citation source"
      >
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold">
            Source{citation.page_no != null ? ` · page ${citation.page_no}` : ""}
          </h3>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex min-h-touch min-w-[44px] items-center justify-center rounded-md hover:bg-black/[0.04]"
            aria-label="Close"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        {citation.excerpt && (
          <p className="mt-3 text-sm leading-relaxed text-foreground whitespace-pre-wrap">
            {citation.excerpt}
          </p>
        )}
        {citation.document_id && (
          <div className="mt-4 overflow-hidden rounded-lg border border-border">
            <iframe
              title="Cited page"
              src={`${fileUrl(citation.document_id)}${
                citation.page_no ? `#page=${citation.page_no}` : ""
              }`}
              className="h-64 w-full bg-white"
            />
          </div>
        )}
      </aside>
    </>
  );
}
