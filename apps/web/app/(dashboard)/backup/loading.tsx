import { Skeleton } from "@workspace/ui/primitives/skeleton"

export default function BackupLoading() {
  return (
    <div
      className="flex flex-1 flex-col gap-5"
      aria-label="در حال بارگذاری پشتیبان‌گیری"
    >
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-36 w-full rounded-2xl" />
      <div className="space-y-2.5">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} className="h-20 w-full rounded-2xl" />
        ))}
      </div>
    </div>
  )
}
