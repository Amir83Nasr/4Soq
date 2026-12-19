"use client"

import { Button } from "@workspace/ui/primitives/button"
import { BusyRefreshIcon } from "@workspace/ui/primitives/busy-refresh-icon"
import { toast } from "@workspace/ui/primitives/sonner"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@workspace/ui/primitives/tooltip"
import { toPersianDigits } from "@workspace/ui/lib/number"

import { api, type CompetitorSyncStatus } from "@/lib/api"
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

/** Remaining time of the running refresh, rounded to whole minutes. */
function formatEta(seconds: number): string {
  if (seconds < 60) return "کمتر از یک دقیقه دیگر"
  return `حدود ${toPersianDigits(Math.ceil(seconds / 60))} دقیقه دیگر`
}

export function CompetitorSyncPanel({
  initialLastSuccess = null,
  onStatus,
  onSynced,
  onUnauthorized,
}: Props) {
  const { status, trigger, loading, running, busy, now } =
    useSyncPoller<CompetitorSyncStatus>({
      fetchStatus: api.competitorStatusSignal,
      triggerSync: api.competitorSync,
      initialLastSuccess,
      onStatus,
      onSynced,
      onUnauthorized,
      progressOf: (data) => data.running_done ?? 0,
      stuckMessage:
        "به‌روزرسانی بیش از حد طول کشیده است؛ بعداً وضعیت را بررسی کنید.",
      onFinished: (data, failed) => {
        const summary =
          data.last_checked > 0
            ? ` — ${toPersianDigits(data.last_updated)} موفق، ${toPersianDigits(data.last_failed)} ناموفق`
            : ""
        const blockedNote =
          data.last_blocked > 0
            ? ` (${toPersianDigits(data.last_blocked)} لینک به دلیل محدودیت بررسی نشد)`
            : ""
        if (failed) {
          const detail = data.last_error
            ? `: ${toPersianDigits(data.last_error)}`
            : ""
          toast.error(`آخرین به‌روزرسانی قیمت رقبا ناموفق بود${detail}`)
        } else if (data.last_partial) {
          toast.info(
            `مهلت این به‌روزرسانی تمام شد و لینک‌های باقی‌مانده بررسی نشدند${summary}${blockedNote}؛ برای ادامه دوباره بزنید.`
          )
        } else {
          toast.success(`قیمت رقبا به‌روزرسانی شد${summary}${blockedNote}`)
        }
      },
    })

  const disabled = busy
  const failed = status !== null && !running && lastRunFailed(status)
  // Percentage of the current run's links; null before the first status tick
  // and for a run with no active links (an indeterminate "running" state).
  const progressTotal = status?.running_total ?? 0
  const progressDone = status?.running_done ?? 0
  const progressPercent =
    progressTotal > 0
      ? Math.min(100, Math.round((progressDone / progressTotal) * 100))
      : null
  // Remaining time from the observed average rate; hidden until a few seconds
  // of progress exist so the first estimate is not noisy.
  const startedAt =
    status?.running_since != null ? Date.parse(status.running_since) : null
  const elapsedSeconds =
    startedAt !== null && !Number.isNaN(startedAt)
      ? Math.max(0, (now - startedAt) / 1000)
      : 0
  const etaSeconds =
    running &&
    progressPercent !== null &&
    progressDone > 0 &&
    progressTotal > progressDone &&
    elapsedSeconds >= 5
      ? ((progressTotal - progressDone) * elapsedSeconds) / progressDone
      : null

  return (
    // Labeled buttons on every breakpoint (same look as all other buttons:
    // h-11 touch target on mobile, h-9 on sm+, unified rounded-2xl). The two
    // panels stack full-width on mobile so the Persian labels never clip.
    <div className="flex w-full flex-col gap-2 sm:w-56 sm:shrink-0">
      <Button
        onClick={trigger}
        disabled={disabled}
        aria-busy={busy}
        variant="outline"
        className="h-11 w-full justify-center gap-2 rounded-2xl sm:h-9"
      >
        <BusyRefreshIcon busy={busy} />
        <span className="sm:hidden">
          {running && progressPercent !== null
            ? `در حال به‌روزرسانی ${toPersianDigits(progressPercent)}٪`
            : "به‌روزرسانی قیمت رقبا"}
        </span>
        <span className="hidden sm:inline">به‌روزرسانی قیمت رقبا</span>
      </Button>
      {/* Two-line reserve (32px) covers the running line + bar and a wrapped
          error, so status states swap without moving the content below. */}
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
        ) : running ? (
          <div className="flex flex-col gap-1">
            {progressPercent !== null ? (
              <>
                <Tooltip>
                  <TooltipTrigger render={<span className="cursor-help" />}>
                    {toPersianDigits(progressPercent)}٪ —{" "}
                    {toPersianDigits(progressDone)} از{" "}
                    {toPersianDigits(progressTotal)} لینک
                    {(status?.running_failed ?? 0) > 0 ? (
                      <span className="text-destructive">
                        {" · "}
                        {toPersianDigits(status?.running_failed ?? 0)} ناموفق
                      </span>
                    ) : null}
                    {etaSeconds !== null ? (
                      <span> · {formatEta(etaSeconds)}</span>
                    ) : null}
                  </TooltipTrigger>
                  <TooltipContent side="top">
                    <span className="flex flex-col gap-0.5">
                      <span>
                        {toPersianDigits(status?.running_updated ?? 0)} موفق ·{" "}
                        {toPersianDigits(status?.running_failed ?? 0)} ناموفق
                        {(status?.running_blocked ?? 0) > 0
                          ? ` (${toPersianDigits(status?.running_blocked ?? 0)} بلاک‌شده)`
                          : null}
                      </span>
                    </span>
                  </TooltipContent>
                </Tooltip>
                <div
                  role="progressbar"
                  aria-label="پیشرفت به‌روزرسانی قیمت رقبا"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={progressPercent}
                  className="h-1 w-full overflow-hidden rounded-full bg-muted"
                >
                  <div
                    className="h-full rounded-full bg-primary transition-[width] duration-500 ease-out"
                    style={{ width: `${progressPercent}%` }}
                  />
                </div>
              </>
            ) : (
              <span>به‌روزرسانی قیمت رقبا در حال اجراست</span>
            )}
          </div>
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
            {status.last_partial ? " (ناقص — ادامه بدهید)" : null}
          </span>
        ) : (
          <span>هنوز قیمت رقبا به‌روزرسانی نشده است.</span>
        )}
      </div>
    </div>
  )
}
