export type DocStatus = "processing" | "ready" | "failed" | "needs_review";

export interface DocumentItem {
  id: string;
  filename: string;
  doc_type: string | null;
  upload_date: string;
  status: DocStatus;
  parse_confidence: number | null;
  has_version_conflict: boolean;
  effective_date: string | null;
}

export interface DocumentStatus {
  document_id: string;
  status: DocStatus;
  parse_confidence: number | null;
  doc_type: string | null;
  failure_reason: string | null;
  has_version_conflict: boolean;
}

export interface ExtractedField {
  field_name: string;
  field_value: string;
  source_page: number | null;
  confidence: number | null;
  source_bbox: string | null;
}

export interface Citation {
  chunk_id: string;
  document_id: string;
  page_no: number | null;
  section_path?: string | null;
  excerpt?: string | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  confidence?: number | null;
  verified?: boolean | null;
  streaming?: boolean;
}

export interface VersionConflict {
  doc_type: string;
  document_ids: string[];
  filenames: string[];
  message: string;
}

export interface ChatSessionSummary {
  session_id: string;
  title: string;
  last_message_at: string;
  message_count: number;
}

export interface ChatHistoryItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: Citation[] | null;
  confidence?: number | null;
  verified?: boolean | null;
  created_at: string;
}
