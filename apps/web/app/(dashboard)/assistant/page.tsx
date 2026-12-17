import type { Metadata } from "next"
import { redirect } from "next/navigation"

import { getSessionAdmin } from "@/lib/auth"
import { isAdmin } from "@/lib/session"
import { AssistantChat } from "./_components/assistant-chat"

export const metadata: Metadata = { title: "چهارسوق | دستیار هوشمند" }

export default async function AssistantPage() {
  const user = await getSessionAdmin()
  if (!user) redirect("/login")
  if (!isAdmin(user.role)) redirect("/dashboard")
  return <AssistantChat />
}
