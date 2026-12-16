import type { Metadata } from "next"
import { redirect } from "next/navigation"

import { PageHeader } from "@workspace/ui/layout/page-header"

import { getSessionAdmin } from "@/lib/auth"
import { isAdmin } from "@/lib/session"

export const metadata: Metadata = { title: "چهارسوق | تنظیمات" }

export default async function SettingsLayout({
  children,
}: {
  children: React.ReactNode
}) {
  const user = await getSessionAdmin()
  if (!user) redirect("/login")
  // Settings change shop-wide behaviour, so the read-only role never sees them.
  if (!isAdmin(user.role)) redirect("/products")
  return (
    <div className="flex flex-1 flex-col gap-4 sm:gap-6">
      {/* Section navigation lives in the sidebar submenu, so the layout only
          provides the title band and the content column. */}
      <PageHeader title="تنظیمات" subtitle="پیکربندی فروشگاه" />
      <div className="flex min-w-0 flex-col gap-4">{children}</div>
    </div>
  )
}
