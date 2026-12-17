import { Card, CardContent, CardHeader } from "@workspace/ui/primitives/card"
import { Skeleton } from "@workspace/ui/primitives/skeleton"

export default function SettingsLoading() {
  return (
    <div
      className="grid gap-4 sm:grid-cols-2"
      aria-label="در حال بارگذاری تنظیمات"
    >
      {Array.from({ length: 5 }, (_, i) => (
        <Card key={i} aria-hidden="true">
          <CardHeader>
            <Skeleton className="h-5 w-28" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-2/3" />
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-1/2" />
            <Skeleton className="h-5 w-28" />
          </CardContent>
        </Card>
      ))}
    </div>
  )
}
