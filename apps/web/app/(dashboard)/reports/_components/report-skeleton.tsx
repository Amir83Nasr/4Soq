import { Card, CardContent, CardHeader } from "@workspace/ui/primitives/card"
import { Skeleton } from "@workspace/ui/primitives/skeleton"

/** Matches one `KpiCard` on the report page. */
export function ReportKpisSkeleton() {
  return (
    <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
      {Array.from({ length: 4 }, (_, index) => (
        <Card key={index} aria-hidden="true">
          <CardContent className="flex flex-col gap-1 px-4 py-3.5 sm:px-5 sm:py-4">
            <Skeleton className="h-5 w-24" />
            <Skeleton className="h-8 w-28" />
            <Skeleton className="h-4 w-32" />
          </CardContent>
        </Card>
      ))}
    </div>
  )
}

/** Matches the category/model breakdown chart card. */
export function ReportBreakdownChartSkeleton() {
  return (
    <Card aria-hidden="true">
      <CardHeader>
        <Skeleton className="h-5 w-72 max-w-full" />
        <Skeleton className="h-4 w-full max-w-md" />
      </CardHeader>
      <CardContent>
        <div className="flex flex-col gap-4">
          <Skeleton className="h-64 w-full rounded-xl sm:h-72" />
          <div className="flex flex-col gap-2">
            <Skeleton className="h-4 w-28" />
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              {Array.from({ length: 4 }, (_, index) => (
                <Skeleton key={index} className="h-11 rounded-xl" />
              ))}
            </div>
          </div>
          <div className="flex flex-col gap-2">
            <Skeleton className="h-4 w-32" />
            <div className="grid gap-2 sm:grid-cols-2">
              {Array.from({ length: 4 }, (_, index) => (
                <Skeleton key={index} className="h-8 rounded-xl" />
              ))}
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}

/** Report body placeholder, matching KPIs, chart, tabs, and invoice rows. */
export function ReportDataSkeleton() {
  return (
    <div
      role="status"
      aria-label="در حال بارگذاری گزارش…"
      className="space-y-4"
    >
      <span className="sr-only">در حال بارگذاری گزارش…</span>
      <ReportKpisSkeleton />
      <ReportBreakdownChartSkeleton />
      <div className="space-y-3">
        <Skeleton className="h-9 w-64 rounded-2xl" />
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="h-12 w-full rounded-2xl" />
        ))}
      </div>
    </div>
  )
}

/** Route-level placeholder for a report detail page (header + toolbar + body). */
export function ReportDetailLoading() {
  return (
    <div
      className="flex flex-1 flex-col gap-4 sm:gap-6"
      aria-label="در حال بارگذاری گزارش"
    >
      <div className="flex flex-col items-center gap-4 text-center md:flex-row md:items-start md:justify-between md:text-start">
        <div className="flex flex-col items-center gap-2 md:items-start">
          <Skeleton className="h-8 w-40" />
          <Skeleton className="h-5 w-64 max-w-full" />
        </div>
        <div className="flex w-full flex-wrap items-center justify-center gap-2 sm:w-auto">
          <Skeleton className="h-11 w-40 rounded-xl md:h-8" />
          <Skeleton className="h-11 w-32 rounded-xl md:h-8" />
        </div>
      </div>

      <div className="flex flex-col gap-2 md:hidden">
        <div className="flex items-center gap-2">
          <Skeleton className="h-11 flex-1 rounded-2xl" />
          <Skeleton className="size-11 shrink-0 rounded-2xl" />
        </div>
      </div>

      <div className="hidden md:block">
        <div className="rounded-2xl border bg-card p-3">
          <div className="flex flex-wrap gap-3">
            <Skeleton className="h-9 min-w-56 flex-1 rounded-xl" />
            <Skeleton className="h-9 w-44 rounded-xl" />
            <Skeleton className="h-9 w-44 rounded-xl" />
          </div>
        </div>
      </div>

      <ReportDataSkeleton />
    </div>
  )
}
