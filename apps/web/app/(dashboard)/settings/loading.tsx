import { Skeleton } from "@workspace/ui/primitives/skeleton"

export default function SettingsLoading() {
  return (
    <div
      className="grid gap-4 sm:grid-cols-2"
      aria-label="در حال بارگذاری تنظیمات"
    >
      {Array.from({ length: 5 }).map((_, i) => (
        <Skeleton key={i} className="h-36 w-full rounded-2xl" />
      ))}
    </div>
  )
}
