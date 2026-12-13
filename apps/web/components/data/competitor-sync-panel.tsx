"use client"

import { useCallback, useEffect, useRef, useState } from "react"

import { Button } from "@workspace/ui/primitives/button"
import { BusyRefreshIcon } from "@workspace/ui/primitives/busy-refresh-icon"
import { toast } from "@workspace/ui/primitives/sonner"
import { PersianDateTime } from "@workspace/ui/persian/persian-date"
import { formatPersianDateTime } from "@workspace/ui/lib/date"
import { toPersianDigits } from "@workspace/ui/lib/number"
import { formatPersianRelativeTime } from "@workspace/ui/lib/relative-time"
import { api, ApiRequestError, type CompetitorSyncStatus } from "@/lib/api"

/** Poll while a run is active (fast) and when idle (catches completion). */
const RUNNING_POLL_MS = 2_000
const IDLE_POLL_MS = 45_000
/** A run that makes no progress for this many polls is treated as stuck. */
const MAX_RUNNING_POLLS = 600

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

/** The last attempt failed when it recorded an error after the last success. */
function lastRunFailed(status: CompetitorSyncStatus): boolean {
  if (!status.last_error) return false
  if (!status.last_success_at) return true
  if (!status.last_attempt_at) return false
  return (
    Date.parse(status.last_attempt_at) >= Date.parse(status.last_success_at)
  )
}

/** Relative moment with the exact time as a hover tooltip. */
function RelativeMoment({ value, now }: { value: string; now: number }) {
  const relative = formatPersianRelativeTime(value, now)
  if (relative === null) return <PersianDateTime value={value} />
  return <span title={formatPersianDateTime(value)}>{relative}</span>
}

export function CompetitorSyncPanel({
  initialLastSuccess = null,
  onStatus,
  onSynced,
  onUnauthorized,
}: Props) {
  const [status, setStatus] = useState<CompetitorSyncStatus | null>(null)
  const [triggering, setTriggering] = useState(false)
  // True after the first status round-trip settles (success or failure), so a
  // failed first fetch still re-enables the manual button instead of locking
  // it in a loading state.
  const [primed, setPrimed] = useState(false)
  // Bumped after every manual press so the poll loop restarts at once and
  // the running state shows without waiting for the next idle tick.
  const [pollBump, setPollBump] = useState(0)
  // True after a manual press until the first status round-trip for that press
  // settles. Keeps the button busy instead of flickering idle → running while
  // the request and the poller race.
  const [settling, setSettling] = useState(false)
  // Refreshes relative timestamps ("۵ دقیقه پیش") without a status fetch.
  const [now, setNow] = useState(() => Date.now())

  const lastSuccess = useRef<string | null>(initialLastSuccess)
  const triggeringRef = useRef(false)
  const pollingRef = useRef(false)
  const pollsRef = useRef(0)
  // Last completed-link count seen while running; advances reset the stuck
  // counter so a long but progressing run is never reported as hung.
  const lastProgressRef = useRef(0)
  // The run those counters belong to, so a fresh run starts from zero even if
  // the previous one advanced the count high.
  const lastRunRef = useRef<string | null>(null)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const onSyncedRef = useRef(onSynced)
  const onUnauthorizedRef = useRef(onUnauthorized)
  const onStatusRef = useRef(onStatus)
  // Last run we reported to the user, so each attempt is toasted once.
  const reportedAttempt = useRef<string | null | undefined>(undefined)
  onSyncedRef.current = onSynced
  onUnauthorizedRef.current = onUnauthorized
  onStatusRef.current = onStatus

  const handle = useCallback((err: unknown) => {
    if (err instanceof ApiRequestError && err.status === 401) {
      onUnauthorizedRef.current()
      return
    }
    toast.error(err instanceof Error ? err.message : "خطایی رخ داد.")
  }, [])

  // Poll loop: one request in flight at a time, sequential timeouts (no
  // overlap), aborted on unmount. Transient errors just schedule the next tick.
  // A manual press restarts the loop via `pollBump` for instant feedback.
  useEffect(() => {
    const ticker = setInterval(() => setNow(Date.now()), 30_000)
    let cancelled = false
    // A manual press bumps `pollBump` to restart this effect. Run the first
    // tick immediately so completion is noticed without waiting for the full
    // idle interval; subsequent ticks keep the normal running/idle cadence.
    let delay = pollBump > 0 ? 0 : IDLE_POLL_MS

    const schedule = () => {
      if (!cancelled) timerRef.current = setTimeout(tick, delay)
    }

    const tick = async () => {
      if (cancelled) return
      if (pollingRef.current) {
        schedule()
        return
      }
      pollingRef.current = true
      const controller = new AbortController()
      abortRef.current = controller
      try {
        const data = await api.competitorStatusSignal(controller.signal)
        if (cancelled) return
        const runKey = data.running ? data.running_since : null
        if (runKey !== lastRunRef.current) {
          lastRunRef.current = runKey
          lastProgressRef.current = 0
          pollsRef.current = 0
        }
        const done = data.running_done ?? 0
        if (!data.running) {
          pollsRef.current = 0
        } else if (done > lastProgressRef.current) {
          lastProgressRef.current = done
          pollsRef.current = 0
        } else {
          pollsRef.current += 1
        }
        delay = data.running ? RUNNING_POLL_MS : IDLE_POLL_MS
        setStatus(data)
        onStatusRef.current?.(data.last_success_at)
        // Report the outcome of a finished run once. The status line stays
        // authoritative; the toast just makes the result noticeable.
        const attempt = data.last_attempt_at ?? data.last_success_at
        const firstPoll = reportedAttempt.current === undefined
        if (firstPoll) {
          // The initial status may describe an old run; don't toast for it.
          reportedAttempt.current = attempt
        } else if (
          !data.running &&
          attempt !== null &&
          reportedAttempt.current !== attempt
        ) {
          reportedAttempt.current = attempt
          if (lastRunFailed(data)) {
            const detail = data.last_error
              ? `: ${toPersianDigits(data.last_error)}`
              : ""
            toast.error(`آخرین به‌روزرسانی قیمت رقبا ناموفق بود${detail}`)
          } else if (data.last_partial) {
            toast.info("مهلت این به‌روزرسانی تمام شد؛ برای ادامه دوباره بزنید.")
          } else {
            toast.success("قیمت رقبا به‌روزرسانی شد.")
          }
        }
        // Re-fetch the catalog whenever a run finishes (success or failure)
        // so bulk price updates land without a full page reload.
        if (
          lastSuccess.current !== null &&
          data.last_success_at !== lastSuccess.current
        ) {
          onSyncedRef.current()
        }
        lastSuccess.current = data.last_success_at
      } catch (err: unknown) {
        // Temporary network/status errors change nothing visible: keep the
        // table, the last-known run state, and just retry on the next tick.
        if (err instanceof ApiRequestError && err.status === 401) {
          onUnauthorizedRef.current()
        }
      } finally {
        pollingRef.current = false
        if (!cancelled) {
          setPrimed(true)
          setSettling(false)
        }
        if (pollsRef.current > MAX_RUNNING_POLLS) {
          pollsRef.current = 0
          delay = IDLE_POLL_MS
          if (!cancelled) {
            toast.error(
              "به‌روزرسانی بیش از حد طول کشیده است؛ بعداً وضعیت را بررسی کنید."
            )
          }
        }
        schedule()
      }
    }

    void tick()
    return () => {
      cancelled = true
      pollingRef.current = false
      clearInterval(ticker)
      if (timerRef.current) clearTimeout(timerRef.current)
      abortRef.current?.abort()
    }
  }, [pollBump])

  async function runSync() {
    // Synchronous guard runs before any await, so double clicks are inert.
    if (triggeringRef.current) return
    triggeringRef.current = true
    setTriggering(true)
    try {
      await api.competitorSync()
      // The completion (or failure) toast comes from the poll loop once the
      // run finishes; a 202 only means the request was accepted, so no
      // immediate "sent" toast here.
      // 409 = another run already owns the lock; the poller already shows
      // it as running, nothing extra to start.
    } catch (err: unknown) {
      if (err instanceof ApiRequestError && err.status === 409) {
        // Another run is already in progress; the poll shows its state.
        toast.info("همگام‌سازی دیگری از قبل در حال اجراست.")
      } else {
        handle(err)
      }
    } finally {
      triggeringRef.current = false
      setTriggering(false)
      // Restart the poll loop at once: the running state (and, moments
      // later, the new success timestamp) shows without idle delay.
      setSettling(true)
      setPollBump((b) => b + 1)
    }
  }

  // While a run is active the backend owns the state: on the next poll the
  // completion is detected through `last_success_at` and the table refreshes.
  // The button stays disabled with a spinning icon until the first status
  // round-trip completes, so it reads as loading instead of active-but-stale.
  const loading = status === null && !primed
  const running = triggering || settling || status?.running === true
  // Unified button animation: spinning icon during the initial load and while
  // a run is active — identical in both sync panels.
  const busy = !primed || running
  const disabled = !primed || running
  const failed = status !== null && !running && lastRunFailed(status)
  // Percentage of the current run's links; null before the first status tick
  // and for a run with no active links (an indeterminate "running" state).
  const progressTotal = status?.running_total ?? 0
  const progressDone = status?.running_done ?? 0
  const progressPercent =
    progressTotal > 0
      ? Math.min(100, Math.round((progressDone / progressTotal) * 100))
      : null

  return (
    // Labeled buttons on every breakpoint (same look as all other buttons:
    // h-11 touch target on mobile, h-9 on sm+, unified rounded-2xl). The two
    // panels stack full-width on mobile so the Persian labels never clip.
    <div className="flex w-full flex-col gap-2 sm:w-56 sm:shrink-0">
      <Button
        onClick={runSync}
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
      {/* Reserve the running layout (two text lines + the progress bar) so
          short/long status states swap without moving the content below. */}
      <div
        className="hidden min-h-10 w-full text-start text-xs leading-4 text-muted-foreground sm:block"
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
          <div className="flex flex-col gap-0.5">
            <span>
              {progressPercent !== null
                ? `${toPersianDigits(progressPercent)}٪ — ${toPersianDigits(progressDone)} از ${toPersianDigits(progressTotal)} لینک`
                : "به‌روزرسانی قیمت رقبا در حال اجراست"}
            </span>
            {progressPercent !== null ? (
              <>
                <span>
                  {toPersianDigits(status?.running_updated ?? 0)} موفق ·{" "}
                  {toPersianDigits(status?.running_failed ?? 0)} ناموفق
                </span>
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
            ) : null}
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
