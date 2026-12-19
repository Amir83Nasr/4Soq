"use client"

import { FileDown } from "lucide-react"

import { Button } from "@workspace/ui/primitives/button"
import { toast } from "@workspace/ui/primitives/sonner"
import {
  formatPersianDate,
  formatPersianTime,
  formatPersianWeekday,
} from "@workspace/ui/lib/date"

import { downloadAnalysisDocx } from "@/lib/analysis-docx"

/**
 * Exports an AI analysis markdown report as a formatted RTL A4 Word (.docx)
 * file with universal Tahoma font (Arial fallback), stripped markdown syntax,
 * and native Word tables. Uses an ASCII English filename.
 */
export function DownloadDocxButton({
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
  function handleDownload() {
    try {
      const dateLabel = generatedAt
        ? `${formatPersianWeekday(generatedAt)} · ${formatPersianDate(generatedAt)} · ساعت ${formatPersianTime(generatedAt)}`
        : undefined
      downloadAnalysisDocx({
        title,
        subtitle,
        dateLabel,
        content,
        generatedAt,
        fileName,
      })
      toast.success("فایل ورد دانلود شد.")
    } catch {
      toast.error("دانلود فایل ورد انجام نشد.")
    }
  }

  return (
    <Button
      type="button"
      variant="outline"
      onClick={handleDownload}
      disabled={disabled || content === ""}
      className={className}
    >
      <FileDown className="size-3.5" aria-hidden="true" />
      دانلود فایل ورد
    </Button>
  )
}
