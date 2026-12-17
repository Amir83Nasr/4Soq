import { Skeleton } from "@workspace/ui/primitives/skeleton"
import { SalesPlansSkeleton } from "./_components/sales-plans-skeleton"

export default function SalesPlansLoading() {
  return (
    <div
      className="flex flex-1 flex-col gap-4"
      aria-label="در حال بارگذاری طرح‌های فروش"
    >
      <div className="flex flex-col items-center gap-2 text-center md:items-start md:text-start">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-5 w-72 max-w-full" />
      </div>
      <SalesPlansSkeleton />
    </div>
  )
}
