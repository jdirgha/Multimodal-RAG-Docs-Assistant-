"use client";

import { ChevronRight, Trash2 } from "lucide-react";
import { DocTypeBadge, StatusBadge } from "@/components/Badges";
import type { DocumentItem } from "@/lib/types";

type Props = {
  doc: DocumentItem;
  onOpen: () => void;
  onDelete: () => void;
};

export function DocumentCard({ doc, onOpen, onDelete }: Props) {
  return (
    <div
      onClick={onOpen}
      onKeyDown={(e) => {
        if (e.key === "Enter") onOpen();
      }}
      role="button"
      tabIndex={0}
      className="group flex cursor-pointer items-stretch gap-0 overflow-hidden rounded-2xl border border-border/70 bg-white/55 transition-all duration-200 hover:-translate-y-0.5 hover:border-accent/35 hover:bg-white/85 hover:shadow-soft"
    >
      <span
        aria-hidden
        className="w-1.5 shrink-0 bg-gradient-to-b from-accent to-highlight transition-all group-hover:w-2"
      />
      <div className="flex min-w-0 flex-1 items-center gap-3 px-4 py-3.5">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium text-ink">{doc.filename}</p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <DocTypeBadge type={doc.doc_type} />
            <StatusBadge status={doc.status} />
            {doc.has_version_conflict && (
              <span className="text-xs font-semibold text-amber">Conflict</span>
            )}
          </div>
        </div>
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onDelete();
          }}
          className="shrink-0 rounded-lg p-2 text-muted transition-colors hover:bg-danger/10 hover:text-danger"
          aria-label={`Delete ${doc.filename}`}
        >
          <Trash2 className="h-4 w-4" />
        </button>
        <ChevronRight className="h-4 w-4 shrink-0 text-muted transition-transform group-hover:translate-x-0.5 group-hover:text-accent" />
      </div>
    </div>
  );
}
