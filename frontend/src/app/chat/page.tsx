import { randomUUID } from "crypto";
import { redirect } from "next/navigation";

export default function ChatIndexPage() {
  redirect(`/chat/${randomUUID()}`);
}
