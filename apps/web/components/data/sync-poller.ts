"use client"

import { useCallback, useEffect, useRef, useState } from "react"

import { toast } from "@workspace/ui/primitives/sonner"

import { ApiRequestError } from "@/lib/api"

/** Poll while a run is active (fast) and when idle (catches completion). */
export const RUNNING_POLL_MS = 2_000
export const IDLE_POLL_MS = 45_000
/** A run that makes no progress for this many polls is treated as stuck. */
export const MAX_RUNNING_POLLS = 600

export interface SyncStatusLike {
  running: boolean
  last_attempt_at: string | null
  last_success_at: string | null
  last_error: string | null
}

/** The last attempt failed when it recorded an error after the last success. */
export function lastRunFailed(status: SyncStatusLike): boolean {
  if (!status.last_error) return false
  if (!status.last_success_at) return true
  if (!status.last_attempt_at) return false
  return (
    Date.parse(status.last_attempt_at) >= Date.parse(status.last_success_at)
  )
}

interface SyncPollerOptions<T extends SyncStatusLike> {
  fetchStatus: (signal: AbortSignal) => Promise<T>
  triggerSync: () => Promise<unknown>
  /**
   * Last successful sync the table already reflects. Seeding the poller with
   * this (instead of null) lets the first tick notice a run that finished
   * while the route was unmounted.
   */
  initialLastSuccess?: string | null
  /** Keeps the shared baseline current so the next mount can compare again. */
  onStatus?: (lastSuccessAt: string | null) => void
  /** Bumped once per new successful sync — the table re-fetches in place. */
  onSynced: () => void
  onUnauthorized: () => void
  /** Completed items in the current run; resets the stuck counter. */
  progressOf?: (status: T) => number
  /** Called once per finished run, after the first observed status. */
  onFinished?: (status: T, failed: boolean) => void
  /** Message shown when a run makes no progress for too long. */
  stuckMessage?: string
  /** Status the caller already has, shown until the first poll settles. */
  initialStatus?: T | null
  /** Poll immediately on mount instead of waiting for the idle interval. */
  pollImmediately?: boolean
}

/**
 * Status poller shared by the Parsina and competitor panels: one request in
 * flight, sequential timeouts (no overlap), aborted on unmount, and a manual
 * trigger that restarts the loop immediately.
 */
export function useSyncPoller<T extends SyncStatusLike>({
  fetchStatus,
  triggerSync,
  initialLastSuccess = null,
  onStatus,
  onSynced,
  onUnauthorized,
  progressOf,
  onFinished,
  stuckMessage = "همگام‌سازی بیش از حد طول کشیده است؛ بعداً وضعیت را بررسی کنید.",
  initialStatus = null,
  pollImmediately = false,
}: SyncPollerOptions<T>) {
  const [status, setStatus] = useState<T | null>(initialStatus)
  const [triggering, setTriggering] = useState(false)
  // True after the first status round-trip settles, so a failed first fetch
  // re-enables the button instead of locking it in a loading state.
  const [primed, setPrimed] = useState(false)
  // Bumped after a manual press so the poll loop restarts at once.
  const [pollBump, setPollBump] = useState(0)
  // True after a manual press until the first status round-trip settles.
  const [settling, setSettling] = useState(false)
  // Refreshes relative timestamps without a status fetch.
  const [now, setNow] = useState(() => Date.now())

  const lastSuccess = useRef<string | null>(initialLastSuccess)
  const triggeringRef = useRef(false)
  const pollingRef = useRef(false)
  const pollsRef = useRef(0)
  const wasRunningRef = useRef(false)
  const lastProgressRef = useRef(0)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const onSyncedRef = useRef(onSynced)
  const onUnauthorizedRef = useRef(onUnauthorized)
  const onStatusRef = useRef(onStatus)
  const onFinishedRef = useRef(onFinished)
  const progressOfRef = useRef(progressOf)
  const stuckMessageRef = useRef(stuckMessage)
  // Last run reported to the user, so each attempt is toasted once.
  const reportedAttempt = useRef<string | null | undefined>(
    initialStatus
      ? (initialStatus.last_attempt_at ?? initialStatus.last_success_at)
      : undefined
  )
  onSyncedRef.current = onSynced
  onUnauthorizedRef.current = onUnauthorized
  onStatusRef.current = onStatus
  onFinishedRef.current = onFinished
  progressOfRef.current = progressOf
  stuckMessageRef.current = stuckMessage

  const handle = useCallback((err: unknown) => {
    if (err instanceof ApiRequestError && err.status === 401) {
      onUnauthorizedRef.current()
      return
    }
    toast.error(err instanceof Error ? err.message : "خطایی رخ داد.")
  }, [])

  useEffect(() => {
    const ticker = setInterval(() => setNow(Date.now()), 30_000)
    let cancelled = false
    // A manual press restarts this effect; run the first tick immediately so
    // completion is noticed without waiting for the idle interval.
    let delay = pollBump > 0 || pollImmediately ? 0 : IDLE_POLL_MS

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
        const data = await fetchStatus(controller.signal)
        if (cancelled) return
        if (data.running && !wasRunningRef.current) {
          pollsRef.current = 0
          lastProgressRef.current = 0
        }
        wasRunningRef.current = data.running
        const progress = progressOfRef.current?.(data)
        if (!data.running) {
          pollsRef.current = 0
        } else if (progress !== undefined) {
          if (progress > lastProgressRef.current) {
            lastProgressRef.current = progress
            pollsRef.current = 0
          } else {
            pollsRef.current += 1
          }
        } else {
          pollsRef.current += 1
        }
        delay = data.running ? RUNNING_POLL_MS : IDLE_POLL_MS
        setStatus(data)
        onStatusRef.current?.(data.last_success_at)

        // Report the outcome of a finished run once.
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
          onFinishedRef.current?.(data, lastRunFailed(data))
        }

        // Re-fetch the catalog whenever a run finishes so manual and scheduled
        // updates land without a full page reload.
        if (
          lastSuccess.current !== null &&
          data.last_success_at !== lastSuccess.current
        ) {
          onSyncedRef.current()
        }
        lastSuccess.current = data.last_success_at
      } catch (err: unknown) {
        // Temporary errors change nothing visible; retry on the next tick.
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
            toast.error(stuckMessageRef.current)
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
  }, [pollBump, fetchStatus, pollImmediately])

  const trigger = useCallback(async () => {
    // Synchronous guard runs before any await, so double clicks are inert.
    if (triggeringRef.current) return
    triggeringRef.current = true
    setTriggering(true)
    try {
      await triggerSync()
      // Completion (or failure) is reported by the poll loop; a 202 only
      // means the request was accepted.
    } catch (err: unknown) {
      if (err instanceof ApiRequestError && err.status === 409) {
        toast.info("همگام‌سازی دیگری از قبل در حال اجراست.")
      } else {
        handle(err)
      }
    } finally {
      triggeringRef.current = false
      setTriggering(false)
      setSettling(true)
      setPollBump((b) => b + 1)
    }
  }, [handle, triggerSync])

  const running = triggering || settling || status?.running === true

  return {
    status,
    trigger,
    primed,
    now,
    loading: status === null && !primed,
    running,
    busy: !primed || running,
  }
}
