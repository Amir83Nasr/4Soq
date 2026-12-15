"use client"

import { api, type DashboardAnalysisFilters } from "@/lib/api"
import { StreamedAnalysisDialog } from "@/components/ai/streamed-analysis-dialog"

/**
 * Owner/admin action: opens the saved dashboard analysis or streams a fresh
 * one on demand for the selected activity window. Viewers never see the
 * action because generation spends provider tokens.
 */
export function DashboardAIAnalysis({
  canManage,
  filters,
  periodLabel,
}: {
  canManage: boolean
  filters: DashboardAnalysisFilters
  periodLabel: string
}) {
  if (!canManage) return null
  return (
    <StreamedAnalysisDialog
      key={[filters.period, filters.from_date, filters.to_date].join("|")}
      triggerLabel="تحلیل با هوش مصنوعی"
      title="تحلیل داشبورد"
      description={`فروش، خرید، موجودی، ترکیب بخش‌ها و اختلاف قیمت رقبا در بازه ${periodLabel} همراه با مقایسه با دوره قبل. این تحلیل بر پایه داده لحظه تولید است و جای تصمیم نهایی مدیر را نمی‌گیرد.`}
      loadSaved={() => api.dashboardAnalysisReport(filters)}
      start={(handlers, signal) =>
        api.streamDashboardAnalysis(filters, handlers, signal)
      }
    />
  )
}
