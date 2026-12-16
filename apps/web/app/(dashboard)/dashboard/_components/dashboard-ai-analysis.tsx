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
  defaultName,
}: {
  canManage: boolean
  filters: DashboardAnalysisFilters
  defaultName: string
}) {
  if (!canManage) return null
  const contextKey = [
    "dashboard",
    filters.period,
    filters.from_date,
    filters.to_date,
  ].join("|")
  return (
    <StreamedAnalysisDialog
      key={contextKey}
      taskKey={contextKey}
      scope="dashboard"
      defaultName={defaultName}
      notifyLabel="تحلیل داشبورد"
      triggerLabel="تحلیل با هوش مصنوعی"
      title="تحلیل داشبورد"
      loadSaved={() => api.dashboardAnalysisReport(filters)}
      start={(handlers, signal) =>
        api.streamDashboardAnalysis(filters, handlers, signal)
      }
    />
  )
}
