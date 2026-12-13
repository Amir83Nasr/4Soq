"use client"

import { Button } from "@workspace/ui/primitives/button"
import { BusyRefreshIcon } from "@workspace/ui/primitives/busy-refresh-icon"
import { toast } from "@workspace/ui/primitives/sonner"
import { toPersianDigits } from "@workspace/ui/lib/number"

import { api } from "@/lib/api"
import { RelativeMoment } from "./relative-moment"
import { lastRunFailed, useSyncPoller } from "./sync-poller"

interface Props {
  /**
   * Last successful sync the table already reflects. Seeding the poller with
   * this (instead of null) lets the first tick notice a run that finished
   * while the products route was unmounted.
   */
  initialLastSuccess?: string | null
  /** Keeps the shared baseline current so the next mount can compare again. */
  onStatus?: (lastSuccessAt: string | null) => void
  /** Bumped once per new successful sync — table re-fetches in place. */
  onSynced: () => void
  onUnauthorized: () => void
}

export function ParsinaSyncPanel({
  initialLastSuccess = null,
  onStatus,
  onSynced,
  onUnauthorized,
}: Props) {
  const { status, trigger, loading, running, busy, now } = useSyncPoller({
    fetchStatus: api.parsinaStatusSignal,
    triggerSync: api.parsinaSync,
    initialLastSuccess,
    onStatus,
    onSynced,
    onUnauthorized,
    onFinished: (data, failed) => {
      if (failed) {
        const detail = data.last_error
          ? `: ${toPersianDigits(data.last_error)}`
          : ""
        toast.error(`آخرین به‌روزرسانی از پارسینا ناموفق بود${detail}`)
      } else {
        toast.success("داده‌ها از پارسینا به‌روزرسانی شدند.")
      }
    },
  })

  const notConfigured = status !== null && !status.configured
  const disabled = busy || notConfigured
  const failed =
    status !== null && !running && !notConfigured && lastRunFailed(status)

  return (
    // Labeled buttons on every breakpoint (same look as all other buttons:
    // h-11 touch target on mobile, h-9 on sm+, unified rounded-2xl). The two
    // panels stack full-width on mobile so the Persian labels never clip.
    <div className="flex w-full flex-col gap-2 sm:w-56 sm:shrink-0">
      <Button
        onClick={trigger}
        disabled={disabled}
        aria-busy={busy}
        className="h-11 w-full justify-center gap-2 rounded-2xl sm:h-9"
      >
        <BusyRefreshIcon busy={busy} />
        <span>به‌روزرسانی از پارسینا</span>
      </Button>
      {/* Two-line reserve: short/long status states swap without moving
          the content below. leading-4 locks the math (2 × 16px = min-h-8). */}
      <div
        className="hidden min-h-8 w-full text-start text-xs leading-4 text-muted-foreground sm:block"
        aria-live="polite"
      >
        {loading ? (
          <span className="inline-flex h-4 items-center">
            <span
              aria-hidden="true"
              className="inline-block h-3 w-40 animate-pulse rounded bg-muted"
            />
            <span className="sr-only">در حال بارگذاری وضعیت…</span>
          </span>
        ) : notConfigured ? (
          <span>
            {status?.source === "csv"
              ? "فایل داده آزمایشی محصولات یافت نشد."
              : status?.source === "dev"
                ? "اتصال دیتابیس dev تنظیم نشده است."
                : "اتصال پارسینا تنظیم نشده است."}
          </span>
        ) : running ? (
          <span>همگام‌سازی در حال اجراست</span>
        ) : failed && status?.last_error ? (
          <span className="text-destructive">
            آخرین تلاش ناموفق بود
            {status.last_attempt_at ? (
              <>
                {" — "}
                <RelativeMoment value={status.last_attempt_at} now={now} />
              </>
            ) : null}
            {": "}
            {toPersianDigits(status.last_error)}
          </span>
        ) : status?.last_success_at ? (
          <span>
            آخرین به‌روزرسانی موفق:{" "}
            <RelativeMoment value={status.last_success_at} now={now} />
          </span>
        ) : (
          <span>هنوز به‌روزرسانی موفقی انجام نشده است.</span>
        )}
      </div>
    </div>
  )
}
