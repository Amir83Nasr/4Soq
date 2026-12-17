import { Skeleton } from "@workspace/ui/primitives/skeleton"

/**
 * Route-level fallback for the dashboard segment. Kept shape-only (no imports
 * from the client view) but mirrors its layout: header, tab row, toolbar,
 * KPIs, trend chart, then the category split and alerts.
 */
export default function DashboardPageLoading() {
  return (
    <div
      className="flex flex-1 flex-col gap-6"
      aria-label="در حال بارگذاری داشبورد"
    >
      <div className="flex flex-col items-center gap-2 text-center md:items-start md:text-start">
        <Skeleton className="h-8 w-32" />
        <Skeleton className="h-5 w-72 max-w-full" />
      </div>
      <div className="flex flex-col gap-2">
        <Skeleton className="h-9 w-64 rounded-2xl" />
        <div className="flex flex-col gap-4 pt-2">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <Skeleton className="h-4 w-60" />
            <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
              <Skeleton className="h-11 flex-1 rounded-xl sm:h-8 sm:w-40 sm:flex-none" />
              <Skeleton className="h-11 flex-1 rounded-xl sm:h-8 sm:w-28 sm:flex-none" />
              <Skeleton className="h-11 flex-1 rounded-xl sm:h-8 sm:w-40 sm:flex-none" />
            </div>
          </div>
          <div className="grid gap-2.5 sm:grid-cols-3">
            {Array.from({ length: 3 }, (_, i) => (
              <div
                key={i}
                className="rounded-2xl border bg-card px-4 py-3.5 ring-1 ring-foreground/10 sm:px-5 sm:py-4"
              >
                <Skeleton className="h-5 w-20" />
                <Skeleton className="mt-1 h-8 w-32" />
                <Skeleton className="mt-1 h-4 w-24" />
              </div>
            ))}
          </div>
          <div className="rounded-2xl border bg-card py-4 ring-1 ring-foreground/10">
            <div className="flex flex-wrap items-center justify-between gap-2 px-4">
              <Skeleton className="h-5 w-36" />
              <Skeleton className="h-8 w-48 rounded-2xl" />
            </div>
            <div className="mt-4 px-4">
              <Skeleton className="h-4 w-24" />
            </div>
            <div className="mt-4 px-4">
              <Skeleton className="h-72 w-full rounded-xl sm:h-80" />
            </div>
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-2xl border bg-card py-4 ring-1 ring-foreground/10">
              <div className="px-4">
                <Skeleton className="h-5 w-40" />
              </div>
              <div className="mt-4 flex flex-col items-center gap-4 px-4 sm:flex-row">
                <Skeleton className="size-44 shrink-0 rounded-full" />
                <div className="flex w-full flex-col gap-2">
                  {Array.from({ length: 4 }, (_, i) => (
                    <Skeleton key={i} className="h-4 w-full" />
                  ))}
                </div>
              </div>
            </div>
            <div className="rounded-2xl border bg-card py-4 ring-1 ring-foreground/10">
              <div className="px-4">
                <Skeleton className="h-5 w-40" />
              </div>
              <div className="mt-4 grid gap-3 px-4 sm:grid-cols-2">
                {Array.from({ length: 2 }, (_, i) => (
                  <Skeleton key={i} className="h-20 rounded-2xl" />
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
