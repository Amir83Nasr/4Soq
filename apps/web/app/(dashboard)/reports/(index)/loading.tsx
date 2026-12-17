import { Skeleton } from "@workspace/ui/primitives/skeleton"

export default function ReportsLoading() {
  return (
    <div
      className="flex flex-1 flex-col gap-6"
      aria-label="در حال بارگذاری گزارش‌ها"
    >
      <div className="flex flex-col items-center gap-2 text-center md:items-start md:text-start">
        <Skeleton className="h-8 w-32" />
        <Skeleton className="h-5 w-64 max-w-full" />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        {Array.from({ length: 2 }, (_, i) => (
          <div
            key={i}
            className="rounded-2xl border bg-card p-4 ring-1 ring-foreground/10"
          >
            <Skeleton className="mb-2 size-10 rounded-2xl" />
            <Skeleton className="h-5 w-32" />
            <Skeleton className="mt-2 h-4 w-full" />
            <Skeleton className="mt-1.5 h-4 w-3/4" />
            <Skeleton className="mt-5 h-5 w-28" />
          </div>
        ))}
      </div>
    </div>
  )
}
