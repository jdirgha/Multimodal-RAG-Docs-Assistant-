import { cn } from "@/lib/utils";
import type { DocStatus } from "@/lib/types";

const styles: Record<DocStatus, string> = {
  processing: "bg-accent-soft text-accent",
  ready: "bg-[#e4f5ea] text-[#1f6b45]",
  failed: "bg-[#fde8e0] text-danger",
  needs_review: "bg-amber-soft text-amber",
};

export function StatusBadge({ status }: { status: DocStatus }) {
  if (status === "needs_review") return null;
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-semibold capitalize tracking-wide",
        styles[status] || "bg-stone-100 text-muted"
      )}
    >
      {status === "processing" && (
        <span className="mr-1.5 inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
      )}
      {status.replace("_", " ")}
    </span>
  );
}

export function DocTypeBadge({ type }: { type: string | null }) {
  return (
    <span className="inline-flex items-center rounded-md border border-border/80 bg-white/70 px-2 py-0.5 text-[11px] font-medium capitalize text-muted">
      {type ? type.replace(/_/g, " ") : "unclassified"}
    </span>
  );
}
