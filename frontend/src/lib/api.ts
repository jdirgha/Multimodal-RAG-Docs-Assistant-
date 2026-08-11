import type {
  ChatHistoryItem,
  ChatSessionSummary,
  DocumentItem,
  DocumentStatus,
  ExtractedField,
  VersionConflict,
} from "./types";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, init);
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || res.statusText);
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export function fileUrl(documentId: string): string {
  return `${API_URL}/documents/${documentId}/file`;
}

export async function listDocuments(): Promise<DocumentItem[]> {
  return request("/documents");
}

export async function uploadDocument(file: File): Promise<{ document_id: string; status: string }> {
  const form = new FormData();
  form.append("file", file);
  return request("/documents/upload", { method: "POST", body: form });
}

export async function getStatus(id: string): Promise<DocumentStatus> {
  return request(`/documents/${id}/status`);
}

export async function getFields(id: string): Promise<ExtractedField[]> {
  return request(`/documents/${id}/fields`);
}

export async function deleteDocument(id: string): Promise<void> {
  return request(`/documents/${id}`, { method: "DELETE" });
}

export async function listConflicts(): Promise<{ conflicts: VersionConflict[] }> {
  return request("/documents/conflicts/list");
}

export async function getChatHistory(sessionId: string): Promise<ChatHistoryItem[]> {
  return request(`/chat/${sessionId}/history`);
}

export async function listChatSessions(): Promise<ChatSessionSummary[]> {
  return request("/chat/sessions");
}

export async function deleteChatSession(sessionId: string): Promise<void> {
  return request(`/chat/sessions/${sessionId}`, { method: "DELETE" });
}

export type StreamHandlers = {
  onToken: (text: string) => void;
  onReplace: (text: string) => void;
  onFinal: (data: {
    citations: unknown[];
    confidence: number;
    verified: boolean;
  }) => void;
  onDone?: () => void;
  onError?: (err: Error) => void;
};

export async function streamChat(
  payload: { session_id: string; message: string; document_ids?: string[] },
  handlers: StreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_URL}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!res.ok || !res.body) {
    throw new Error(await res.text());
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const part of parts) {
      const line = part
        .split("\n")
        .filter((l) => l.startsWith("data:"))
        .map((l) => l.slice(5).trim())
        .join("");
      if (!line) continue;
      try {
        const evt = JSON.parse(line);
        if (evt.type === "token") handlers.onToken(evt.text || "");
        else if (evt.type === "replace") handlers.onReplace(evt.text || "");
        else if (evt.type === "final")
          handlers.onFinal({
            citations: evt.citations || [],
            confidence: evt.confidence ?? 0,
            verified: !!evt.verified,
          });
        else if (evt.type === "done") handlers.onDone?.();
      } catch {
        // ignore malformed chunks
      }
    }
  }
}

export { API_URL };
