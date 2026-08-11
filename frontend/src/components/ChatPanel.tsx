"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Paperclip, Send, Sparkles, UploadCloud } from "lucide-react";
import {
  getChatHistory,
  getStatus,
  listDocuments,
  streamChat,
  uploadDocument,
} from "@/lib/api";
import type { ChatMessage, Citation, DocumentItem } from "@/lib/types";
import { cn } from "@/lib/utils";

const PROMPTS = [
  "What is this document about?",
  "When does my policy expire?",
  "What's my closing balance?",
];

function notifySessionsChanged() {
  window.dispatchEvent(new Event("chat:sessions-changed"));
}

export function ChatPanel({ sessionId }: { sessionId: string }) {
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [uploadingNames, setUploadingNames] = useState<string[]>([]);
  const bottomRef = useRef<HTMLDivElement>(null);
  const dragDepth = useRef(0);

  const refreshDocs = useCallback(async () => {
    try {
      const d = await listDocuments();
      setDocs(d.filter((x) => x.status === "ready" || x.status === "needs_review"));
    } catch {
      /* non-critical */
    }
  }, []);

  useEffect(() => {
    void refreshDocs();
  }, [refreshDocs]);

  useEffect(() => {
    let alive = true;
    setHistoryLoading(true);
    getChatHistory(sessionId)
      .then((items) => {
        if (!alive) return;
        setMessages(
          items.map((it) => ({
            id: it.id,
            role: it.role,
            content: it.content,
            citations: it.citations ?? undefined,
            confidence: it.confidence,
            verified: it.verified,
          }))
        );
      })
      .catch(() => {})
      .finally(() => {
        if (alive) setHistoryLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [sessionId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const toggleDoc = (id: string) => {
    setSelected((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const handleUpload = useCallback(
    async (files: File[]) => {
      const names = files.map((f) => f.name);
      setUploadingNames((n) => [...n, ...names]);
      try {
        const uploaded = await Promise.all(files.map((f) => uploadDocument(f)));
        // Wait for ingestion to actually finish (not just the upload POST,
        // which returns while status is still "processing") so the chip
        // only appears once the document is really queryable.
        await Promise.all(
          uploaded.map(async ({ document_id }) => {
            for (let i = 0; i < 30; i++) {
              const s = await getStatus(document_id);
              if (s.status !== "processing") return;
              await new Promise((r) => setTimeout(r, 2000));
            }
          })
        );
        await refreshDocs();
      } catch {
        /* surfaced implicitly by the doc never showing up as ready */
      } finally {
        setUploadingNames((n) => n.filter((x) => !names.includes(x)));
      }
    },
    [refreshDocs]
  );

  // Drop-anywhere-to-upload: window-level listeners avoid the flicker a
  // nested-element dragenter/dragleave pair would cause across a message
  // thread with many children, and gate on Files so a text-selection drag
  // never triggers the overlay.
  useEffect(() => {
    const hasFiles = (e: DragEvent) =>
      !!e.dataTransfer && Array.from(e.dataTransfer.types).includes("Files");

    const onDragEnter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      dragDepth.current += 1;
      setDragActive(true);
    };
    const onDragOver = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
    };
    const onDragLeave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      dragDepth.current = Math.max(0, dragDepth.current - 1);
      if (dragDepth.current === 0) setDragActive(false);
    };
    const onDrop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      dragDepth.current = 0;
      setDragActive(false);
      const files = Array.from(e.dataTransfer?.files ?? []);
      if (files.length) void handleUpload(files);
    };

    window.addEventListener("dragenter", onDragEnter);
    window.addEventListener("dragover", onDragOver);
    window.addEventListener("dragleave", onDragLeave);
    window.addEventListener("drop", onDrop);
    return () => {
      window.removeEventListener("dragenter", onDragEnter);
      window.removeEventListener("dragover", onDragOver);
      window.removeEventListener("dragleave", onDragLeave);
      window.removeEventListener("drop", onDrop);
    };
  }, [handleUpload]);

  const send = async (preset?: string) => {
    const text = (preset ?? input).trim();
    if (!text || sending) return;
    if (!preset) setInput("");
    const userMsg: ChatMessage = {
      id: crypto.randomUUID(),
      role: "user",
      content: text,
    };
    const assistantId = crypto.randomUUID();
    setMessages((m) => [
      ...m,
      userMsg,
      { id: assistantId, role: "assistant", content: "", streaming: true },
    ]);
    setSending(true);

    try {
      await streamChat(
        {
          session_id: sessionId,
          message: text,
          document_ids: selected.length ? selected : undefined,
        },
        {
          onToken: (t) => {
            setMessages((m) =>
              m.map((msg) =>
                msg.id === assistantId
                  ? { ...msg, content: msg.content + t }
                  : msg
              )
            );
          },
          onReplace: (t) => {
            setMessages((m) =>
              m.map((msg) => (msg.id === assistantId ? { ...msg, content: t } : msg))
            );
          },
          onFinal: (data) => {
            setMessages((m) =>
              m.map((msg) =>
                msg.id === assistantId
                  ? {
                      ...msg,
                      streaming: false,
                      citations: data.citations as Citation[],
                      confidence: data.confidence,
                      verified: data.verified,
                    }
                  : msg
              )
            );
          },
        }
      );
    } catch (e) {
      setMessages((m) =>
        m.map((msg) =>
          msg.id === assistantId
            ? {
                ...msg,
                streaming: false,
                content:
                  msg.content ||
                  (e instanceof Error ? e.message : "Something went wrong"),
                confidence: 0,
              }
            : msg
        )
      );
    } finally {
      setSending(false);
      setMessages((m) =>
        m.map((msg) => (msg.id === assistantId ? { ...msg, streaming: false } : msg))
      );
      notifySessionsChanged();
    }
  };

  return (
    <div className="relative mx-auto flex min-h-full max-w-chat flex-col px-4">
      <div className="sticky top-0 z-20 -mx-4 border-b border-border/60 bg-[#f3f7f4]/90 px-4 py-4 backdrop-blur-md">
        <div className="mb-3 flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-accent" />
          <p className="font-display text-xl tracking-tight text-ink">Ask your documents</p>
        </div>
        <div className="flex gap-2 overflow-x-auto pb-1">
          <button
            type="button"
            onClick={() => setSelected([])}
            className={cn(
              "shrink-0 rounded-xl border px-3 py-2 text-xs font-semibold min-h-touch transition-colors",
              selected.length === 0
                ? "border-ink bg-ink text-white"
                : "border-border/80 bg-white/50 text-muted hover:border-accent/40"
            )}
          >
            Everything
          </button>
          {docs.map((d) => (
            <button
              key={d.id}
              type="button"
              onClick={() => toggleDoc(d.id)}
              className={cn(
                "shrink-0 max-w-[10rem] truncate rounded-xl border px-3 py-2 text-xs font-semibold min-h-touch transition-colors",
                selected.includes(d.id)
                  ? "border-accent bg-accent-soft text-accent-deep"
                  : "border-border/80 bg-white/50 text-muted hover:border-accent/40"
              )}
              title={d.filename}
            >
              {d.filename}
            </button>
          ))}
          {uploadingNames.map((name) => (
            <span
              key={name}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-dashed border-accent/40 bg-accent-soft/50 px-3 py-2 text-xs font-semibold text-accent-deep"
            >
              <Loader2 className="h-3 w-3 animate-spin" />
              {name}
            </span>
          ))}
        </div>
      </div>

      <div className="flex-1 space-y-4 py-5">
        {historyLoading && (
          <div className="flex justify-center py-10">
            <Loader2 className="h-5 w-5 animate-spin text-muted" />
          </div>
        )}

        {!historyLoading && messages.length === 0 && (
          <div className="animate-rise py-10 text-center">
            <p className="font-display text-2xl tracking-tight text-ink">
              Curious about a date, balance, or clause?
            </p>
            <p className="mx-auto mt-2 max-w-sm text-sm text-muted">
              Ask about a date, an amount, or a clause — I&apos;ll read the document for you.
            </p>
            <div className="mt-6 flex flex-wrap justify-center gap-2">
              {PROMPTS.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => void send(p)}
                  className="rounded-xl border border-border/80 bg-white/60 px-3 py-2 text-left text-sm text-ink transition-all hover:-translate-y-0.5 hover:border-accent/40 hover:bg-accent-soft/50"
                >
                  {p}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <div
            key={m.id}
            className={cn(
              "flex animate-message",
              m.role === "user" ? "justify-end" : "justify-start"
            )}
          >
            <div
              className={cn(
                "max-w-[90%] px-4 py-3 text-sm leading-relaxed shadow-soft",
                m.role === "user"
                  ? "rounded-2xl rounded-br-md bg-ink text-white"
                  : "rounded-2xl rounded-bl-md border border-border/70 bg-white/80 text-foreground"
              )}
            >
              <p className="whitespace-pre-wrap">
                {m.content ||
                  (m.streaming ? (
                    <span className="inline-flex gap-1">
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent [animation-delay:0ms]" />
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent [animation-delay:120ms]" />
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent [animation-delay:240ms]" />
                    </span>
                  ) : (
                    ""
                  ))}
              </p>
            </div>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      <div className="sticky bottom-0 z-20 -mx-4 border-t border-border/60 bg-[#f3f7f4]/90 px-4 py-3 backdrop-blur-md">
        <div className="mx-auto flex max-w-chat items-end gap-2">
          <input
            id="chat-file-input"
            type="file"
            className="hidden"
            multiple
            accept=".pdf,.docx,.png,.jpg,.jpeg,.webp,.tif,.tiff,.bmp,.txt,.md,image/*"
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              if (files.length) void handleUpload(files);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            onClick={() => document.getElementById("chat-file-input")?.click()}
            className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-border/80 bg-white/70 text-muted transition-colors hover:border-accent/40 hover:text-accent"
            aria-label="Attach a file"
          >
            <Paperclip className="h-4 w-4" />
          </button>
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void send();
              }
            }}
            rows={1}
            placeholder="Ask anything in your docs…"
            className="max-h-32 min-h-touch flex-1 resize-none rounded-2xl border border-border/80 bg-white/80 px-4 py-3 text-sm outline-none transition-shadow focus:border-accent focus:shadow-[0_0_0_3px_rgba(15,118,110,0.15)]"
          />
          <button
            type="button"
            disabled={sending || !input.trim()}
            onClick={() => void send()}
            className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-accent text-white transition-transform hover:bg-accent-deep enabled:hover:-translate-y-0.5 disabled:opacity-40"
            aria-label="Send"
          >
            <Send className="h-4 w-4" />
          </button>
        </div>
      </div>

      {dragActive && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-ink/40 backdrop-blur-sm">
          <div className="mx-4 flex flex-col items-center gap-3 rounded-2.5xl border-2 border-dashed border-accent bg-white/95 px-10 py-12 text-center shadow-soft">
            <UploadCloud className="h-10 w-10 text-accent" />
            <p className="font-display text-xl text-ink">Drop to upload</p>
            <p className="text-sm text-muted">
              PDFs, images, and text documents become askable right away.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
