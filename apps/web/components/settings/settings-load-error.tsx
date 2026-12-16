"use client"

import { RefreshCw } from "lucide-react"

import { Button } from "@workspace/ui/primitives/button"

/** Error state for settings forms: never render editable defaults on failure. */
export function SettingsLoadError({
  message,
  onRetry,
}: {
  message: string
  onRetry: () => void
}) {
  return (
    <div
      role="alert"
      className="flex flex-col items-start gap-3 rounded-2xl border border-destructive/30 bg-destructive/5 p-4 sm:flex-row sm:items-center sm:justify-between"
    >
      <div className="space-y-1">
        <p className="text-sm font-medium">دریافت تنظیمات ممکن نشد.</p>
        <p className="text-sm text-muted-foreground">{message}</p>
      </div>
      <Button
        variant="outline"
        onClick={onRetry}
        className="h-11 shrink-0 sm:h-8"
      >
        <RefreshCw aria-hidden="true" />
        تلاش مجدد
      </Button>
    </div>
  )
}
