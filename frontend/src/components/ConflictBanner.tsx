"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle } from "lucide-react";
import { listConflicts } from "@/lib/api";
import type { VersionConflict } from "@/lib/types";

export function ConflictBanner() {
  const [conflicts, setConflicts] = useState<VersionConflict[]>([]);

  useEffect(() => {
    let alive = true;
    const load = () =>
      listConflicts()
        .then((r) => {
          if (alive) setConflicts(r.conflicts || []);
        })
        .catch(() => {});
    load();
    const t = setInterval(load, 15000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  if (!conflicts.length) return null;
  const c = conflicts[0];

  return (
    <div className="border-b border-amber/40 bg-amber-soft/95">
      <div className="mx-auto flex max-w-5xl items-start gap-3 px-4 py-3 text-sm text-amber">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        <p className="flex-1 leading-relaxed">
          {c.message}{" "}
          <Link
            href="/documents"
            className="font-semibold underline decoration-2 underline-offset-2"
          >
            Review documents
          </Link>
        </p>
      </div>
    </div>
  );
}
