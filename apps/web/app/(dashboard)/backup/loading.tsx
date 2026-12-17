import { Skeleton } from "@workspace/ui/primitives/skeleton"

export default function BackupLoading() {
  return (
    <div
      className="flex flex-1 flex-col gap-4 sm:gap-6"
      aria-label="در حال بارگذاری پشتیبان‌گیری"
    >
      <div className="flex flex-col items-center gap-2 text-center md:items-start md:text-start">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-5 w-72 max-w-full" />
      </div>
      <div className="rounded-2xl border bg-card py-4 ring-1 ring-foreground/10">
        <div className="grid gap-1 px-4">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-4 w-72 max-w-full" />
        </div>
        <div className="mt-4 space-y-4 px-4">
          <Skeleton className="h-11 w-36 rounded-xl" />
          <Skeleton className="h-11 w-full rounded-xl sm:h-9" />
        </div>
      </div>
      <div className="rounded-2xl border bg-card py-4 ring-1 ring-foreground/10">
        <div className="grid gap-1 px-4">
          <Skeleton className="h-5 w-48" />
          <Skeleton className="h-4 w-72 max-w-full" />
        </div>
        <div className="mt-4 space-y-6 px-4">
          <Skeleton className="h-11 w-32 rounded-xl" />
          <div className="space-y-2.5">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="h-20 w-full rounded-2xl" />
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
