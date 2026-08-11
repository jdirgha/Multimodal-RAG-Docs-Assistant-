"use client";

import { useCallback, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";

type Props = {
  onUpload: (files: File[]) => Promise<void>;
  busy?: boolean;
};

export function UploadZone({ onUpload, busy }: Props) {
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFiles = useCallback(
    async (list: FileList | null) => {
      if (!list?.length) return;
      await onUpload(Array.from(list));
    },
    [onUpload]
  );

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        void handleFiles(e.dataTransfer.files);
      }}
      className={cn(
        "upload-shell relative mx-auto w-full max-w-xl rounded-2.5xl p-[1px] transition-transform duration-300",
        dragOver && "is-active scale-[1.015]",
        busy && "pointer-events-none opacity-80"
      )}
    >
      <div
        className={cn(
          "relative overflow-hidden rounded-[1.7rem] px-6 py-12 text-center backdrop-blur-sm transition-colors",
          dragOver ? "bg-accent-soft/90" : "bg-white/80"
        )}
      >
        {/* Decorative floating pages */}
        <div
          aria-hidden
          className="pointer-events-none absolute -left-2 top-6 h-16 w-12 rotate-[-12deg] rounded-md border border-border/80 bg-white/90 shadow-soft animate-float-a"
        >
          <div className="m-2 space-y-1">
            <div className="h-1 rounded bg-accent/30" />
            <div className="h-1 w-2/3 rounded bg-border" />
            <div className="h-1 w-5/6 rounded bg-border" />
          </div>
        </div>
        <div
          aria-hidden
          className="pointer-events-none absolute -right-1 bottom-8 h-20 w-14 rotate-[10deg] rounded-md border border-border/80 bg-highlight/40 shadow-soft animate-float-b"
        >
          <div className="m-2 space-y-1">
            <div className="h-1 rounded bg-ink/20" />
            <div className="h-1 w-3/4 rounded bg-ink/15" />
            <div className="h-1 w-1/2 rounded bg-ink/10" />
          </div>
        </div>

        <div className="relative mx-auto mb-5 grid h-16 w-16 place-items-center">
          {!busy && (
            <span
              aria-hidden
              className="pulse-ring absolute inset-0 rounded-full border border-accent/40"
            />
          )}
          {busy ? (
            <Loader2 className="h-9 w-9 animate-spin text-accent" />
          ) : (
            <svg viewBox="0 0 64 64" className="h-16 w-16 text-accent">
              <circle
                cx="32"
                cy="32"
                r="28"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
                className={dragOver ? "dash-ring" : ""}
                opacity="0.35"
              />
              <path
                d="M32 18v20"
                stroke="currentColor"
                strokeWidth="2.5"
                strokeLinecap="round"
              />
              <path
                d="M24 30l8-8 8 8"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <path
                d="M20 44h24"
                stroke="currentColor"
                strokeWidth="2.5"
                strokeLinecap="round"
                opacity="0.5"
              />
            </svg>
          )}
        </div>

        <p className="font-display text-2xl tracking-tight text-ink">
          {dragOver ? "Drop it — I’ll read carefully" : "Toss a document in"}
        </p>
        <p className="mx-auto mt-2 max-w-sm text-sm text-muted">
          Policies, IDs, statements, receipts.
        </p>

        <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
          <button
            type="button"
            onClick={() => inputRef.current?.click()}
            className="inline-flex min-h-touch items-center rounded-xl bg-accent px-5 text-sm font-semibold text-white transition-all hover:bg-accent-deep hover:-translate-y-0.5 active:translate-y-0"
          >
            Browse files
          </button>
        </div>
      </div>

      <input
        ref={inputRef}
        type="file"
        className="hidden"
        multiple
        accept=".pdf,.docx,.png,.jpg,.jpeg,.webp,.tif,.tiff,.bmp,.txt,.md,image/*"
        onChange={(e) => void handleFiles(e.target.files)}
      />
    </div>
  );
}
