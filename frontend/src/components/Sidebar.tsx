"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { FileStack, Plus, Trash2, X } from "lucide-react";
import { deleteChatSession, listChatSessions } from "@/lib/api";
import type { ChatSessionSummary } from "@/lib/types";
import { cn, formatRelativeTime } from "@/lib/utils";

type Props = {
  mobileOpen: boolean;
  onCloseMobile: () => void;
};

export function Sidebar({ mobileOpen, onCloseMobile }: Props) {
  const pathname = usePathname();
  const router = useRouter();
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);

  const activeId = pathname.match(/^\/chat\/([^/]+)/)?.[1] ?? null;

  const refresh = useCallback(async () => {
    try {
      setSessions(await listChatSessions());
    } catch {
      /* sidebar is non-critical — fail quietly */
    }
  }, []);

  useEffect(() => {
    void refresh();
    const onChanged = () => void refresh();
    window.addEventListener("chat:sessions-changed", onChanged);
    return () => window.removeEventListener("chat:sessions-changed", onChanged);
  }, [refresh]);

  const newChat = () => {
    router.push(`/chat/${crypto.randomUUID()}`);
    onCloseMobile();
  };

  const onDelete = async (e: React.MouseEvent, id: string) => {
    e.preventDefault();
    e.stopPropagation();
    if (!confirm("Delete this conversation?")) return;
    setSessions((s) => s.filter((x) => x.session_id !== id));
    await deleteChatSession(id);
    if (activeId === id) router.push("/chat");
  };

  const content = (
    <div className="flex h-full w-72 flex-col border-r border-border/60 bg-[#eef4f0]">
      <div className="flex items-center justify-between gap-2 px-4 py-4">
        <Link
          href="/chat"
          onClick={onCloseMobile}
          className="flex min-w-0 items-center gap-2"
        >
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-ink font-display text-sm leading-none text-highlight">
            D
          </span>
          <span className="truncate font-display text-base tracking-tight text-ink">
            Document Assistant
          </span>
        </Link>
        <button
          type="button"
          onClick={onCloseMobile}
          className="shrink-0 text-muted md:hidden"
          aria-label="Close menu"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      <div className="px-3">
        <button
          type="button"
          onClick={newChat}
          className="flex min-h-touch w-full items-center gap-2 rounded-xl border border-border/70 bg-white/70 px-3 text-sm font-semibold text-ink transition-colors hover:bg-white"
        >
          <Plus className="h-4 w-4 text-accent" /> New chat
        </button>
      </div>

      <div className="mt-4 flex-1 overflow-y-auto px-2 pb-2">
        <p className="px-2.5 pb-1 text-[11px] font-semibold uppercase tracking-wide text-muted">
          Recent
        </p>
        {sessions.length === 0 ? (
          <p className="px-2.5 py-4 text-sm text-muted">No conversations yet</p>
        ) : (
          <ul className="space-y-0.5">
            {sessions.map((s) => (
              <li key={s.session_id}>
                <Link
                  href={`/chat/${s.session_id}`}
                  onClick={onCloseMobile}
                  className={cn(
                    "group flex min-h-touch items-center justify-between gap-2 rounded-lg px-2.5 text-sm transition-colors",
                    activeId === s.session_id
                      ? "bg-accent-soft text-accent-deep"
                      : "text-foreground hover:bg-white/70"
                  )}
                >
                  <span className="min-w-0 flex-1 truncate">{s.title}</span>
                  <span className="shrink-0 text-[11px] text-muted">
                    {formatRelativeTime(s.last_message_at)}
                  </span>
                  <button
                    type="button"
                    onClick={(e) => void onDelete(e, s.session_id)}
                    className="shrink-0 rounded p-1.5 text-muted hover:bg-danger/10 hover:text-danger"
                    aria-label="Delete conversation"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="border-t border-border/60 px-3 py-3">
        <Link
          href="/documents"
          onClick={onCloseMobile}
          className="flex min-h-touch items-center gap-2 rounded-lg px-2.5 text-sm font-medium text-muted transition-colors hover:bg-white/70 hover:text-ink"
        >
          <FileStack className="h-4 w-4" /> Documents
        </Link>
      </div>
    </div>
  );

  return (
    <>
      <div className="hidden md:block">{content}</div>
      {mobileOpen && (
        <div className="fixed inset-0 z-50 md:hidden">
          <div
            className="absolute inset-0 bg-black/30"
            onClick={onCloseMobile}
            aria-hidden
          />
          <div className="absolute inset-y-0 left-0 shadow-soft">{content}</div>
        </div>
      )}
    </>
  );
}
