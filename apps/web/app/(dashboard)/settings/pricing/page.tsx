import type { Metadata } from "next"
import { redirect } from "next/navigation"
import { Sigma } from "lucide-react"

import { SettingsSection } from "@/components/settings/settings-section"
import { SuggestedPriceSettings } from "@/components/settings/suggested-price-settings"
import { getSessionAdmin } from "@/lib/auth"
import { isAdmin } from "@/lib/session"

export const metadata: Metadata = { title: "چهارسوق | تنظیمات — قیمت‌گذاری" }

export default async function PricingPage() {
  const user = await getSessionAdmin()
  if (!user) redirect("/login")
  // Pricing is shop-wide configuration, so viewers never reach it.
  if (!isAdmin(user.role)) redirect("/products")

  return (
    <SettingsSection
      icon={Sigma}
      title="روش تعیین قیمت"
      description="وزن سهم منبع قیمت به‌ازای هر بخش کاتالوگ (۰ تا ۱)؛ مشترک بین هر دو فرمول، و هر کالا حالت خود را انتخاب می‌کند."
    >
      <SuggestedPriceSettings />
    </SettingsSection>
  )
}
