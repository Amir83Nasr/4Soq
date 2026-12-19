"use client"

import { useState } from "react"
import { FileDown } from "lucide-react"

import { Button } from "@workspace/ui/primitives/button"
import { Spinner } from "@workspace/ui/primitives/spinner"
import { toast } from "@workspace/ui/primitives/sonner"

import type {
  CatalogSection,
  DashboardActivity,
  DashboardOverview,
} from "@/lib/api"
import { printPdfDocument } from "@/lib/print-pdf"

/**
 * Exports the dashboard's current period as an A4 black-and-white report:
 * buy/sell activity for the selected window plus the store status (totals,
 * out-of-stock, section and brand stats) shown in the product-status tab.
 */
export function DashboardPdfExport({
  periodLabel,
  overview,
  activity,
  breakdown,
  threshold,
  disabled,
}: {
  periodLabel: string
  overview: DashboardOverview
  activity: DashboardActivity | null
  breakdown: CatalogSection[]
  threshold: number
  disabled: boolean
}) {
  const [exporting, setExporting] = useState(false)

  async function handleExport() {
    if (activity === null || exporting) return
    setExporting(true)
    try {
      const { buildDashboardPdfHtml } = await import("./dashboard-pdf-report")
      const html = buildDashboardPdfHtml({
        periodLabel,
        overview,
        activity,
        breakdown,
        threshold,
      })
      await printPdfDocument(html)
    } catch {
      toast.error("تهیه گزارش پی‌دی‌اف ناموفق بود. دوباره تلاش کنید.")
    } finally {
      setExporting(false)
    }
  }

  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      disabled={disabled || activity === null || exporting}
      onClick={() => void handleExport()}
    >
      {exporting ? (
        <Spinner active />
      ) : (
        <FileDown className="size-4" aria-hidden="true" />
      )}
      دریافت گزارش پی‌دی‌اف
    </Button>
  )
}
