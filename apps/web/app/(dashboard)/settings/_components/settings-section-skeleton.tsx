import { Skeleton } from "@workspace/ui/primitives/skeleton"

/** Matches the `SettingsSection` card shell used by settings subpages. */
export function SettingsSectionSkeleton({
  fields = 2,
  tall = false,
}: {
  fields?: number
  tall?: boolean
}) {
  return (
    <div
      aria-hidden="true"
      className="rounded-2xl border bg-card py-4 ring-1 ring-foreground/10"
    >
      <div className="grid gap-1 px-4">
        <Skeleton className="h-5 w-44 max-w-full" />
        <Skeleton className="h-4 w-72 max-w-full" />
      </div>
      <div className="mt-4 flex flex-col gap-3 px-4">
        {tall ? (
          <Skeleton className="h-28 w-full rounded-xl" />
        ) : (
          Array.from({ length: fields }, (_, i) => (
            <div key={i} className="flex flex-col gap-1.5">
              <Skeleton className="h-4 w-28" />
              <Skeleton className="h-11 w-full rounded-xl sm:h-9" />
            </div>
          ))
        )}
      </div>
    </div>
  )
}
