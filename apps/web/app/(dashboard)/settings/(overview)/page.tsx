import type { Metadata } from "next"
import { redirect } from "next/navigation"

import { SettingsOverview } from "@/components/settings/settings-overview"
import { getSessionAdmin } from "@/lib/auth"
import { isAdmin } from "@/lib/session"

export const metadata: Metadata = { title: "چهارسوق | تنظیمات" }

export default async function SettingsPage() {
  const user = await getSessionAdmin()
  if (!user) redirect("/login")
  if (!isAdmin(user.role)) redirect("/products")
  return <SettingsOverview />
}
