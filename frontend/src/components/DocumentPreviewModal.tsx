"use client";

import { X } from "lucide-react";
import { fileUrl } from "@/lib/api";
import type { DocumentItem } from "@/lib/types";

const IMAGE_EXT = [".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"];

type Props = {
  doc: DocumentItem | null;
  onClose: () => void;
};

export function DocumentPreviewModal({ doc, onClose }: Props) {
  if (!doc) return null;
  const lower = doc.filename.toLowerCase();
  const isPdf = lower.endsWith(".pdf");
  const isImage = IMAGE_EXT.some((ext) => lower.endsWith(ext));

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-4"
      onClick={onClose}
      role="presentation"
    >
      <div
        className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-soft"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label={`Preview of ${doc.filename}`}
      >
        <div className="flex items-center justify-between border-b border-border/70 px-4 py-3">
          <p className="min-w-0 truncate text-sm font-semibold text-ink">{doc.filename}</p>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex min-h-touch min-w-[44px] shrink-0 items-center justify-center rounded-md hover:bg-black/[0.04]"
            aria-label="Close preview"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="flex-1 overflow-auto bg-stone-100">
          {isPdf ? (
            <iframe
              title={doc.filename}
              src={fileUrl(doc.id)}
              className="h-[80vh] w-full bg-white"
            />
          ) : isImage ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={fileUrl(doc.id)}
              alt={doc.filename}
              className="mx-auto max-h-[80vh] w-auto"
            />
          ) : (
            <div className="flex h-[40vh] items-center justify-center p-6">
              <a
                href={fileUrl(doc.id)}
                target="_blank"
                rel="noreferrer"
                className="text-sm font-medium text-accent underline"
              >
                Open original file
              </a>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
