"use client"

import { useState } from "react"
import { FileDown } from "lucide-react"

import { Button } from "@workspace/ui/primitives/button"
import { Spinner } from "@workspace/ui/primitives/spinner"
import { toast } from "@workspace/ui/primitives/sonner"
import {
  formatPersianDate,
  formatPersianTime,
  formatPersianWeekday,
} from "@workspace/ui/lib/date"

import { buildAnalysisPdfDocument } from "@/lib/analysis-pdf"
import { printPdfDocument } from "@/lib/print-pdf"

/**
 * Exports an AI analysis markdown report as an A4 RTL PDF with the app's
 * IRANYekanX font faces embedded directly so layout and Persian ligatures
 * never break when fonts are missing on the viewer's device.
 */
export function DownloadPdfButton({
  title,
  subtitle,
  content,
  generatedAt,
  fileName,
  disabled,
  className,
}: {
  title: string
  subtitle?: string
  content: string
  generatedAt?: Date | null
  fileName: string
  disabled?: boolean
  className?: string
}) {
  const [exporting, setExporting] = useState(false)

  async function handleExport() {
    if (exporting || content === "") return
    setExporting(true)
    try {
      const dateLabel = generatedAt
        ? `${formatPersianWeekday(generatedAt)} · ${formatPersianDate(generatedAt)} · ساعت ${formatPersianTime(generatedAt)}`
        : undefined
      const html = buildAnalysisPdfDocument({
        title,
        subtitle,
        dateLabel,
        content,
        fileName,
      })
      await printPdfDocument(html)
    } catch {
      toast.error("تهیه فایل پی‌دی‌اف انجام نشد. دوباره تلاش کنید.")
    } finally {
      setExporting(false)
    }
  }

  return (
    <Button
      type="button"
      variant="outline"
      onClick={() => void handleExport()}
      disabled={disabled || content === "" || exporting}
      aria-busy={exporting}
      className={className}
    >
      {exporting ? (
        <Spinner active className="size-3.5" />
      ) : (
        <FileDown className="size-3.5" aria-hidden="true" />
      )}
      دانلود فایل پی‌دی‌اف
    </Button>
  )
}
