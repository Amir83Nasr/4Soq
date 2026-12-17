import type { Metadata } from "next"
import { redirect } from "next/navigation"
import { PackageMinus, Scale } from "lucide-react"
import { getSessionAdmin } from "@/lib/auth"
import { isAdmin } from "@/lib/session"

import { CompetitorPriceAlertSettings } from "@/components/settings/competitor-price-alert-settings"
import { InventoryThresholdSettings } from "@/components/settings/inventory-threshold-settings"
import { SettingsSection } from "@/components/settings/settings-section"

export const metadata: Metadata = { title: "چهارسوق | تنظیمات — انبار" }

export default async function InventorySettingsPage() {
  const user = await getSessionAdmin()
  if (!user) redirect("/login")
  if (!isAdmin(user.role)) redirect("/products")

  return (
    <div className="flex flex-col gap-4">
      <SettingsSection
        icon={PackageMinus}
        title="آستانه موجودی کم"
        description="از چه موجودی به پایین، کالا «کم» محسوب شود"
      >
        <InventoryThresholdSettings />
      </SettingsSection>
      <SettingsSection
        icon={Scale}
        title="اختلاف قیمت رقبا"
        description="از چه درصد اختلافی با قیمت رقیب، هشدار داشبورد نمایش داده شود"
      >
        <CompetitorPriceAlertSettings />
      </SettingsSection>
    </div>
  )
}
