import { Skeleton } from "@workspace/ui/primitives/skeleton"

export default function SalesPlansLoading() {
  return (
    <div
      className="flex flex-1 flex-col gap-4"
      aria-label="در حال بارگذاری طرح‌های فروش"
    >
      <Skeleton className="h-16 w-full" />
      <div className="overflow-hidden rounded-2xl border">
        <Skeleton className="h-11 w-full rounded-none" />
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="border-t px-4 py-3">
            <Skeleton className="h-5 w-full" />
          </div>
        ))}
      </div>
    </div>
  )
}
