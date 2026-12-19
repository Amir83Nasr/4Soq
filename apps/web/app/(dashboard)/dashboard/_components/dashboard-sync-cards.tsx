"use client"

import { Database, Store } from "lucide-react"

import { Button } from "@workspace/ui/primitives/button"
import { BusyRefreshIcon } from "@workspace/ui/primitives/busy-refresh-icon"
import { Card, CardContent } from "@workspace/ui/primitives/card"
import { PersianDateTime } from "@workspace/ui/persian/persian-date"
import { toast } from "@workspace/ui/primitives/sonner"
import { formatPersianRelativeTime } from "@workspace/ui/lib/relative-time"
import { toPersianDigits } from "@workspace/ui/lib/number"
import { cn } from "@workspace/ui/lib/utils"

import { api, type CompetitorSyncStatus, type SyncStatus } from "@/lib/api"
import { leaveToLogin } from "@/lib/auth-navigation"
import { lastRunFailed, useSyncPoller } from "@/components/data/sync-poller"

type Tone = "ok" | "bad" | "busy" | "idle"

type SyncState = {
  last_error: string | null
  last_success_at: string | null
  last_attempt_at: string | null
  running: boolean
}

function toneOf(status: SyncState): Tone {
  if (status.running) return "busy"
  if (lastRunFailed(status)) return "bad"
  if (status.last_success_at) return "ok"
  return "idle"
}

const PILL_LABEL: Record<Tone, string> = {
  ok: "به‌روز",
  bad: "خطا در آخرین اجرا",
  busy: "در حال به‌روزرسانی",
  idle: "هنوز انجام نشده",
}

const PILL_CLASS: Record<Tone, string> = {
  ok: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-500",
  bad: "bg-rose-500/10 text-rose-600 dark:text-rose-500",
  busy: "bg-sky-500/10 text-sky-600 dark:text-sky-500",
  idle: "bg-muted text-muted-foreground",
}

/** Remaining time of the running refresh, rounded to whole minutes. */
function formatEta(seconds: number): string {
  if (seconds < 60) return "کمتر از یک دقیقه دیگر"
  return `حدود ${toPersianDigits(Math.ceil(seconds / 60))} دقیقه دیگر`
}

function SyncTime({ value, now }: { value: string; now: number }) {
  const relative = formatPersianRelativeTime(value, now)
  return (
    <>
      <p className="truncate text-xl leading-7 font-bold">
        {relative ?? <PersianDateTime value={value} />}
      </p>
      <p className="truncate text-xs leading-4 text-muted-foreground">
        {relative ? <PersianDateTime value={value} /> : "\u00a0"}
      </p>
    </>
  )
}

type SyncSource = "parsina" | "competitor"
type SyncSourceStatus = SyncStatus | CompetitorSyncStatus

function SyncCard({
  source,
  title,
  actionLabel,
  icon,
  tileClass,
  initialStatus,
  canManage,
  onSynced,
}: {
  source: SyncSource
  title: string
  actionLabel: string
  icon: React.ReactNode
  tileClass: string
  initialStatus: SyncSourceStatus
  canManage: boolean
  onSynced: () => void
}) {
  const { status, trigger, running, busy, now } =
    useSyncPoller<SyncSourceStatus>({
      fetchStatus:
        source === "parsina"
          ? api.parsinaStatusSignal
          : api.competitorStatusSignal,
      triggerSync: source === "parsina" ? api.parsinaSync : api.competitorSync,
      initialLastSuccess: initialStatus.last_success_at,
      initialStatus,
      pollImmediately: true,
      onSynced,
      onUnauthorized: leaveToLogin,
      progressOf:
        source === "competitor"
          ? (data) => (data as CompetitorSyncStatus).running_done ?? 0
          : undefined,
      onFinished: (data, failed) => {
        if (source === "parsina") {
          if (failed) {
            const detail = data.last_error
              ? `: ${toPersianDigits(data.last_error)}`
              : ""
            toast.error(`آخرین به‌روزرسانی از پارسینا ناموفق بود${detail}`)
          } else {
            toast.success("داده‌ها از پارسینا به‌روزرسانی شدند.")
          }
          return
        }
        const competitor = data as CompetitorSyncStatus
        const summary =
          competitor.last_checked > 0
            ? ` — ${toPersianDigits(competitor.last_updated)} موفق، ${toPersianDigits(competitor.last_failed)} ناموفق`
            : ""
        const blockedNote =
          competitor.last_blocked > 0
            ? ` (${toPersianDigits(competitor.last_blocked)} لینک به دلیل محدودیت بررسی نشد)`
            : ""
        if (failed) {
          const detail = competitor.last_error
            ? `: ${toPersianDigits(competitor.last_error)}`
            : ""
          toast.error(`آخرین به‌روزرسانی قیمت رقبا ناموفق بود${detail}`)
        } else if (competitor.last_partial) {
          toast.info(
            `مهلت این به‌روزرسانی تمام شد و لینک‌های باقی‌مانده بررسی نشدند${summary}${blockedNote}؛ برای ادامه دوباره بزنید.`
          )
        } else {
          toast.success(`قیمت رقبا به‌روزرسانی شد${summary}${blockedNote}`)
        }
      },
    })

  const current = status ?? initialStatus
  const tone = toneOf(current)
  const notConfigured =
    source === "parsina" && "configured" in current && !current.configured
  const disabled = busy || notConfigured

  // Competitor runs report link-level progress; Parsina has no sub-progress.
  const competitorStatus =
    source === "competitor" ? (current as CompetitorSyncStatus) : null
  const progressTotal = competitorStatus?.running_total ?? 0
  const progressDone = competitorStatus?.running_done ?? 0
  const progressPercent =
    running && progressTotal > 0
      ? Math.min(100, Math.round((progressDone / progressTotal) * 100))
      : null
  const startedAt =
    competitorStatus?.running_since != null
      ? Date.parse(competitorStatus.running_since)
      : null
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

  const runningDetail =
    source === "competitor"
      ? progressPercent !== null
        ? `${toPersianDigits(progressDone)} از ${toPersianDigits(progressTotal)} لینک${
            (competitorStatus?.running_failed ?? 0) > 0
              ? ` · ${toPersianDigits(competitorStatus?.running_failed ?? 0)} ناموفق`
              : ""
          }${etaSeconds !== null ? ` · ${formatEta(etaSeconds)}` : ""}`
        : "در حال بررسی لینک‌ها…"
      : "در حال دریافت اطلاعات…"

  return (
    <Card>
      <CardContent className="flex flex-col gap-3 px-4 py-3.5 sm:gap-4 sm:px-5 sm:py-4">
        <div className="flex items-center gap-3 sm:gap-4">
          <span className="relative shrink-0">
            <span className={cn("block rounded-2xl p-3", tileClass)}>
              {icon}
            </span>
            {running ? (
              <span
                aria-hidden="true"
                className="absolute -inset-e-1 -top-1 flex size-3"
              >
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-sky-400 opacity-75" />
                <span className="relative inline-flex size-3 rounded-full bg-sky-500 ring-2 ring-background" />
              </span>
            ) : null}
          </span>
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <p className="truncate text-sm font-semibold">{title}</p>
            {/* Reserved two-line height keeps the icon and actions still while
                the status swaps between idle, time, and running. */}
            <div className="flex min-h-12 flex-col justify-center gap-1">
              {running ? (
                <>
                  <p className="animate-pulse truncate text-xl leading-7 font-bold">
                    {progressPercent !== null
                      ? `در حال به‌روزرسانی ${toPersianDigits(progressPercent)}٪`
                      : "در حال همگام‌سازی…"}
                  </p>
                  <p className="truncate text-xs leading-4 text-muted-foreground">
                    {runningDetail}
                  </p>
                </>
              ) : tone === "ok" && current.last_success_at ? (
                <SyncTime value={current.last_success_at} now={now} />
              ) : current.last_attempt_at ? (
                <SyncTime value={current.last_attempt_at} now={now} />
              ) : (
                <p className="text-xl leading-7 font-bold text-muted-foreground">
                  —
                </p>
              )}
            </div>
            {tone === "bad" && current.last_error ? (
              <p
                className="truncate text-xs text-rose-600 dark:text-rose-500"
                title={current.last_error}
              >
                {current.last_error}
              </p>
            ) : null}
          </div>
          <div className="flex shrink-0 flex-col items-center gap-2">
            <span
              className={cn(
                "rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap",
                PILL_CLASS[tone],
                running && "animate-pulse"
              )}
            >
              {PILL_LABEL[tone]}
            </span>
            {canManage ? (
              <Button
                onClick={trigger}
                disabled={disabled}
                aria-busy={busy}
                aria-label={actionLabel}
                variant="outline"
                className="h-11 shrink-0 justify-center gap-2 rounded-2xl has-data-[icon=inline-start]:ps-2.5 max-md:has-data-[icon=inline-start]:ps-4 sm:h-9"
              >
                <BusyRefreshIcon busy={busy} />
                <span>به‌روزرسانی</span>
              </Button>
            ) : null}
          </div>
        </div>
        {source === "competitor" ? (
          progressPercent !== null ? (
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
          ) : (
            <div aria-hidden="true" className="h-1 w-full" />
          )
        ) : null}
      </CardContent>
    </Card>
  )
}

type SyncStatusCardsProps = {
  parsina: SyncStatus | null
  competitor: CompetitorSyncStatus | null
  canManage: boolean
  onSynced: () => void
}

export function SyncStatusCards({
  parsina,
  competitor,
  canManage,
  onSynced,
}: SyncStatusCardsProps) {
  if (parsina === null && competitor === null) return null
  return (
    <div aria-live="polite" className="grid gap-2.5 sm:gap-4 md:grid-cols-2">
      {parsina ? (
        <SyncCard
          source="parsina"
          title="پارسینا"
          actionLabel="به‌روزرسانی از پارسینا"
          icon={<Database className="size-5" aria-hidden="true" />}
          tileClass="bg-primary/10 text-primary"
          initialStatus={parsina}
          canManage={canManage}
          onSynced={onSynced}
        />
      ) : null}
      {competitor ? (
        <SyncCard
          source="competitor"
          title="رقبا"
          actionLabel="به‌روزرسانی قیمت رقبا"
          icon={<Store className="size-5" aria-hidden="true" />}
          tileClass="bg-sky-500/10 text-sky-600 dark:text-sky-500"
          initialStatus={competitor}
          canManage={canManage}
          onSynced={onSynced}
        />
      ) : null}
    </div>
  )
}
