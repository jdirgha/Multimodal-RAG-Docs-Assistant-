import { ChatPanel } from "@/components/ChatPanel";

export default function ChatSessionPage({
  params,
}: {
  params: { sessionId: string };
}) {
  return <ChatPanel key={params.sessionId} sessionId={params.sessionId} />;
}
