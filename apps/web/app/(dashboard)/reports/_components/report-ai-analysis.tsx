"use client"

import { formatJalaliParts, toJalaliPartsUtc } from "@workspace/ui/lib/jalali"

import {
  api,
  type AnalysisHistoryScope,
  type CardexPeriodKey,
  type ReportFilters,
  type ReportKind,
} from "@/lib/api"
import { StreamedAnalysisDialog } from "@/components/ai/streamed-analysis-dialog"

const PERIOD_LABELS: Record<Exclude<CardexPeriodKey, "custom">, string> = {
  today: "امروز",
  "3_days": "۳ روز گذشته",
  "7_days": "۷ روز گذشته",
  "30_days": "۳۰ روز گذشته",
}

function formatDay(iso: string): string {
  return formatJalaliParts(toJalaliPartsUtc(new Date(`${iso}T00:00:00Z`)))
}

function periodLabel(filters: ReportFilters): string {
  const period = filters.period ?? "30_days"
  if (period === "custom" && filters.from_date && filters.to_date) {
    const from = toJalaliPartsUtc(new Date(`${filters.from_date}T00:00:00Z`))
    const to = toJalaliPartsUtc(new Date(`${filters.to_date}T00:00:00Z`))
    return `${formatJalaliParts(from)} تا ${formatJalaliParts(to)}`
  }
  if (period === "custom") return "بازه دلخواه"
  return PERIOD_LABELS[period]
}

/**
 * Owner/admin action inside a report page. The stream starts from the filters
 * the page is showing; the backend builds the data context itself.
 */
export function ReportAIAnalysis({
  canManage,
  kind,
  filters,
  dateRange,
}: {
  canManage: boolean
  kind: ReportKind
  filters: ReportFilters
  dateRange?: { from: string; to: string } | null
}) {
  if (!canManage) return null
  const noun = kind === "sale" ? "فروش" : "خرید"
  const scope: AnalysisHistoryScope =
    kind === "sale" ? "report:sale" : "report:purchase"
  // A new filter set is a new analysis context: remount so the dialog loads
  // the saved report for those filters (the view tab does not change context).
  const contextKey = [
    kind,
    filters.period,
    filters.from_date,
    filters.to_date,
    filters.sale_type_id,
    filters.top_group,
    filters.q,
  ].join("|")
  return (
    <StreamedAnalysisDialog
      key={contextKey}
      taskKey={contextKey}
      scope={scope}
      defaultName={
        dateRange
          ? `از ${formatDay(dateRange.from)} تا ${formatDay(dateRange.to)}`
          : periodLabel(filters)
      }
      notifyLabel={`تحلیل گزارش ${noun}`}
      triggerLabel="تحلیل با هوش مصنوعی"
      title={`تحلیل گزارش ${noun}`}
      loadSaved={() => api.reportAnalysisReport(kind, filters)}
      start={(handlers, signal) =>
        api.streamReportAnalysis(kind, filters, handlers, signal)
      }
    />
  )
}
