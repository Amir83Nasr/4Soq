import { Skeleton } from "@workspace/ui/primitives/skeleton"

export default function AssistantLoading() {
  return (
    <div
      className="flex min-h-0 flex-1 flex-col gap-4"
      aria-label="در حال بارگذاری دستیار هوشمند"
    >
      <div className="flex flex-col items-center gap-2 text-center md:flex-row md:items-start md:justify-between md:text-start">
        <div className="flex flex-col items-center gap-2 md:items-start">
          <Skeleton className="h-8 w-40" />
          <Skeleton className="h-5 w-64 max-w-full" />
        </div>
        <Skeleton className="h-9 w-32 rounded-2xl" />
      </div>
      <div className="flex min-h-[32rem] flex-1 flex-col overflow-hidden rounded-2xl border bg-card ring-1 ring-foreground/10">
        <div className="flex flex-1 flex-col items-center justify-center gap-4 px-4">
          <Skeleton className="size-14 rounded-2xl" />
          <Skeleton className="h-6 w-52" />
          <Skeleton className="h-4 w-80 max-w-full" />
          <div className="grid w-full max-w-2xl gap-2 sm:grid-cols-2">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="h-12 rounded-xl" />
            ))}
          </div>
        </div>
        <div className="border-t border-border/70 p-3">
          <Skeleton className="mx-auto h-12 w-full max-w-3xl rounded-2xl" />
        </div>
      </div>
    </div>
  )
}
