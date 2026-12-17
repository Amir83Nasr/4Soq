import { Skeleton } from "@workspace/ui/primitives/skeleton"

/* Route-level fallback (shown while the products segment streams in). It is a
   lightweight shape-only skeleton — importing the real table module here would
   pull the whole client table into the transition payload. */
export default function ProductsLoading() {
  return (
    <div
      className="flex flex-1 flex-col gap-4"
      aria-label="در حال بارگذاری محصولات"
    >
      <div className="flex flex-col items-center gap-4 text-center md:flex-row md:items-start md:justify-between md:text-start">
        <div className="flex flex-col items-center gap-2 md:items-start">
          <Skeleton className="h-8 w-32" />
          <Skeleton className="h-5 w-44" />
        </div>
        <div className="flex w-full flex-wrap items-center justify-center gap-2 sm:w-auto">
          <Skeleton className="h-11 w-36 rounded-xl md:h-8" />
          <Skeleton className="h-11 w-36 rounded-xl md:h-8" />
          <Skeleton className="h-11 w-36 rounded-xl md:h-8" />
        </div>
      </div>

      <div className="flex items-center gap-2 md:hidden">
        <Skeleton className="h-11 flex-1 rounded-2xl" />
        <Skeleton className="size-11 shrink-0 rounded-2xl" />
      </div>

      <div className="hidden rounded-2xl border bg-card p-3 md:block">
        <div className="flex flex-wrap gap-3">
          <Skeleton className="h-9 min-w-56 flex-1 rounded-xl" />
          <Skeleton className="h-9 w-40 rounded-xl" />
          <Skeleton className="h-9 w-40 rounded-xl" />
          <Skeleton className="h-9 w-40 rounded-xl" />
        </div>
      </div>

      <div className="space-y-2.5 md:hidden">
        {Array.from({ length: 6 }).map((_, i) => (
          <Skeleton key={i} className="h-40 w-full rounded-2xl" />
        ))}
      </div>

      <div className="hidden overflow-hidden rounded-2xl border bg-card md:block">
        <Skeleton className="h-11 w-full rounded-none" />
        {Array.from({ length: 10 }).map((_, i) => (
          <div key={i} className="border-t border-border px-4 py-3">
            <Skeleton className="h-5 w-full" />
          </div>
        ))}
      </div>
    </div>
  )
}
