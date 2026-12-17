import type { Metadata } from "next"

import { PageHeader } from "@workspace/ui/layout/page-header"

export const metadata: Metadata = { title: "چهارسوق | تنظیمات" }

/**
 * Settings shell only. The auth guard lives in each settings page so the
 * page's own loading boundary covers navigation (the dashboard group has no
 * shared loading fallback, so a neutral skeleton never flashes here).
 */
export default function SettingsLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <div className="flex flex-1 flex-col gap-4 sm:gap-6">
      {/* Section navigation lives in the sidebar submenu, so the layout only
          provides the title band and the content column. */}
      <PageHeader title="تنظیمات" subtitle="پیکربندی فروشگاه" />
      <div className="flex min-w-0 flex-col gap-4">{children}</div>
    </div>
  )
}
