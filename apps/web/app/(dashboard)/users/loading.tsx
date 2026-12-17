import { Card, CardContent, CardHeader } from "@workspace/ui/primitives/card"
import { Skeleton } from "@workspace/ui/primitives/skeleton"

export default function UsersLoading() {
  return (
    <div
      className="flex flex-1 flex-col gap-4 sm:gap-6"
      aria-label="در حال بارگذاری کاربران"
    >
      <div className="flex flex-col items-center gap-2 text-center md:items-start md:text-start">
        <Skeleton className="h-8 w-32" />
        <Skeleton className="h-5 w-64 max-w-full" />
      </div>
      <div className="grid gap-4 lg:grid-cols-[22rem_minmax(0,1fr)] lg:items-start">
        <Card aria-hidden="true">
          <CardHeader>
            <Skeleton className="h-5 w-32" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-2/3" />
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {Array.from({ length: 3 }, (_, i) => (
              <div key={i} className="flex flex-col gap-2">
                <Skeleton className="h-5 w-20" />
                <Skeleton className="h-11 w-full rounded-xl md:h-9" />
              </div>
            ))}
            <Skeleton className="h-11 w-full rounded-xl md:h-9" />
          </CardContent>
        </Card>
        <Card aria-hidden="true">
          <CardHeader>
            <Skeleton className="h-5 w-32" />
            <Skeleton className="h-4 w-64 max-w-full" />
          </CardHeader>
          <CardContent className="flex flex-col gap-5">
            <div className="rounded-2xl border border-primary/20 bg-primary/[0.04] p-3.5">
              <div className="flex items-center justify-between gap-2">
                <Skeleton className="h-4 w-20" />
                <Skeleton className="h-5 w-16 rounded-full" />
              </div>
              <div className="mt-3 flex items-center gap-3">
                <Skeleton className="size-11 shrink-0 rounded-full" />
                <div className="flex flex-1 flex-col gap-1.5">
                  <Skeleton className="h-4 w-24" />
                  <Skeleton className="h-3 w-36" />
                </div>
                <Skeleton className="h-5 w-14 rounded-full" />
              </div>
            </div>
            <div className="flex flex-col gap-2">
              <Skeleton className="h-4 w-24 px-1" />
              {Array.from({ length: 3 }, (_, i) => (
                <Skeleton key={i} className="h-14 w-full rounded-2xl" />
              ))}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
