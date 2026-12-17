"use client"

import dynamic from "next/dynamic"
import Link from "next/link"
import { useEffect, useRef, useState } from "react"
import { ShoppingCart, Truck, Wallet } from "lucide-react"

import { Button } from "@workspace/ui/primitives/button"
import { Card, CardContent, CardHeader } from "@workspace/ui/primitives/card"
import { Skeleton } from "@workspace/ui/primitives/skeleton"
import { Spinner } from "@workspace/ui/primitives/spinner"
import { formatJalaliParts, toJalaliPartsUtc } from "@workspace/ui/lib/jalali"
import { Price } from "@workspace/ui/persian/price"

import {
  ApiRequestError,
  GENERIC_ERROR_MESSAGE,
  api,
  type CardexPeriodKey,
  type CatalogSection,
  type DashboardActivity,
  type DashboardAnalysisFilters,
  type DashboardOverview,
} from "@/lib/api"
import { leaveToLogin } from "@/lib/auth-navigation"
import {
  FALLBACK_PERIODS,
  PeriodRangePicker,
  type CustomRange,
} from "@/components/reports/period-range-picker"
import { DashboardAIAnalysis } from "./dashboard-ai-analysis"
import { DashboardAlerts } from "./dashboard-alerts"
import { DashboardPdfExport } from "./dashboard-pdf-export"

export function TrendChartSkeleton() {
  return (
    <Card aria-hidden="true">
      <CardHeader className="gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Skeleton className="h-5 w-36" />
          <Skeleton className="h-8 w-48 rounded-2xl" />
        </div>
        <Skeleton className="h-4 w-24" />
      </CardHeader>
      <CardContent>
        <Skeleton className="h-72 w-full rounded-xl sm:h-80" />
      </CardContent>
    </Card>
  )
}

export function CategoryChartSkeleton() {
  return (
    <Card aria-hidden="true">
      <CardHeader>
        <Skeleton className="h-5 w-40" />
      </CardHeader>
      <CardContent>
        <div className="flex flex-col items-center gap-4 sm:flex-row">
          <Skeleton className="size-44 shrink-0 rounded-full" />
          <div className="flex w-full flex-col gap-2">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="h-4 w-full" />
            ))}
          </div>
        </div>
      </CardContent>
    </Card>
  )
}

const DashboardCategoryChart = dynamic(
  () =>
    import("./dashboard-category-chart").then((m) => m.DashboardCategoryChart),
  { ssr: false, loading: () => <CategoryChartSkeleton /> }
)
const DashboardTrendChart = dynamic(
  () => import("./dashboard-trend-chart").then((m) => m.DashboardTrendChart),
  { ssr: false, loading: () => <TrendChartSkeleton /> }
)

const DEFAULT_PERIOD: CardexPeriodKey = "7_days"

function isoDayToJalali(iso: string) {
  return toJalaliPartsUtc(new Date(`${iso}T00:00:00Z`))
}

function KpiCard({
  icon,
  label,
  hint,
  value,
  loading,
}: {
  icon: React.ReactNode
  label: string
  hint: string
  value: number
  loading: boolean
}) {
  return (
    <Card>
      <CardContent className="flex flex-col gap-1 px-4 py-3.5 sm:px-5 sm:py-4">
        <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
          {icon}
          {label}
        </p>
        {loading ? (
          <Skeleton className="h-8 w-32" />
        ) : (
          <Price value={value} className="text-xl font-bold sm:text-2xl" />
        )}
        <p className="text-xs text-muted-foreground">{hint}</p>
      </CardContent>
    </Card>
  )
}

/**
 * The dashboard's top section: sales/purchases/stock value, the aggregate
 * trend and category charts, and the actionable alerts.
 */
export function DashboardActivitySection({
  overview,
  threshold,
  canManage,
  breakdown,
  initialActivity,
}: {
  overview: DashboardOverview
  threshold: number
  canManage: boolean
  breakdown: CatalogSection[]
  /** Prefetched default-period activity; avoids a skeleton flash on mount. */
  initialActivity?: DashboardActivity | null
}) {
  const [period, setPeriod] = useState<CardexPeriodKey>(DEFAULT_PERIOD)
  const [customRange, setCustomRange] = useState<CustomRange | null>(null)
  const [activity, setActivity] = useState<DashboardActivity | null>(
    initialActivity ?? null
  )
  const [loading, setLoading] = useState(initialActivity == null)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const hadInitialActivityRef = useRef(initialActivity != null)

  useEffect(() => {
    // The manual window is applied only after both ends are confirmed; until
    // then the previous activity stays visible behind the picker.
    if (period === "custom" && customRange === null) return
    // Mount render already carries the prefetched default-period payload.
    if (hadInitialActivityRef.current) {
      hadInitialActivityRef.current = false
      return
    }
    let cancelled = false
    const controller = new AbortController()
    setLoading(true)
    setError(null)

    api
      .dashboardActivity(period, customRange ?? undefined, controller.signal)
      .then((data) => {
        if (!cancelled) setActivity(data)
      })
      .catch((err: unknown) => {
        if (cancelled) return
        if (err instanceof DOMException && err.name === "AbortError") return
        if (err instanceof ApiRequestError && err.status === 401) {
          leaveToLogin()
          return
        }
        setError(
          err instanceof ApiRequestError ? err.message : GENERIC_ERROR_MESSAGE
        )
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
      controller.abort()
    }
  }, [period, customRange, reloadKey])

  const periods = activity?.periods?.length
    ? activity.periods
    : FALLBACK_PERIODS
  const periodLabel =
    period === "custom" && customRange
      ? `${formatJalaliParts(isoDayToJalali(customRange.from))} تا ${formatJalaliParts(isoDayToJalali(customRange.to))}`
      : (periods.find((item) => item.key === period)?.label ?? "۷ روز گذشته")
  const analysisFrom =
    period === "custom" ? customRange?.from : activity?.from_date
  const analysisTo = period === "custom" ? customRange?.to : activity?.to_date
  const analysisDefaultName =
    analysisFrom && analysisTo
      ? `از ${formatJalaliParts(isoDayToJalali(analysisFrom))} تا ${formatJalaliParts(isoDayToJalali(analysisTo))}`
      : periodLabel
  const showActivity = activity !== null
  const refreshing = loading && showActivity
  const analysisFilters: DashboardAnalysisFilters = {
    period,
    from_date: period === "custom" ? customRange?.from : undefined,
    to_date: period === "custom" ? customRange?.to : undefined,
  }
  const analysisReady = period !== "custom" || customRange !== null

  return (
    <section className="flex flex-col gap-4" aria-busy={refreshing}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex items-center gap-3">
          <p className="text-xs text-muted-foreground">
            جمع عملکرد در بازه انتخابی و ترکیب فروش بخش‌ها
          </p>
          {refreshing ? (
            <p
              role="status"
              className="flex items-center gap-1.5 text-xs text-muted-foreground"
            >
              <Spinner active className="size-3.5" />
              در حال به‌روزرسانی…
            </p>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <PeriodRangePicker
            periods={periods}
            period={period}
            onPeriodChange={setPeriod}
            customRange={customRange}
            onCustomRangeChange={setCustomRange}
            fallbackFrom={activity?.from_date ?? null}
            fallbackTo={activity?.to_date ?? null}
            defaultPeriod={DEFAULT_PERIOD}
            ariaLabel="بازه زمانی داشبورد"
            triggerClassName="h-11 w-full sm:h-8 sm:w-auto sm:min-w-40"
          />
          <DashboardPdfExport
            periodLabel={periodLabel}
            overview={overview}
            activity={activity}
            breakdown={breakdown}
            threshold={threshold}
            disabled={!analysisReady || loading}
          />
          {analysisReady ? (
            <DashboardAIAnalysis
              canManage={canManage}
              filters={analysisFilters}
              defaultName={analysisDefaultName}
            />
          ) : null}
        </div>
      </div>

      <div className="grid gap-2.5 sm:grid-cols-3">
        <KpiCard
          icon={<ShoppingCart className="size-4" aria-hidden="true" />}
          label="فروش کل"
          hint={`در ${periodLabel}`}
          value={activity?.sale_total ?? 0}
          loading={loading && !showActivity}
        />
        <KpiCard
          icon={<Truck className="size-4" aria-hidden="true" />}
          label="خرید کل"
          hint={`در ${periodLabel}`}
          value={activity?.purchase_total ?? 0}
          loading={loading && !showActivity}
        />
        <KpiCard
          icon={<Wallet className="size-4" aria-hidden="true" />}
          label="ارزش موجودی"
          hint="مجموع قیمت × موجودی"
          value={overview.stock_value}
          loading={false}
        />
      </div>

      {error ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
        >
          <span>{error}</span>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setReloadKey((key) => key + 1)}
            className="h-9 sm:h-8"
          >
            تلاش مجدد
          </Button>
        </div>
      ) : null}

      {showActivity && activity.configured === false ? (
        <p className="rounded-2xl border border-border/70 bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
          اتصال پارسینا برای نمایش فروش و خرید تنظیم نشده است.{" "}
          <Link href="/settings/sync" className="underline underline-offset-4">
            تنظیم همگام‌سازی
          </Link>
        </p>
      ) : null}

      {showActivity ? (
        <>
          {/* The trend is the decision-making chart: it spans the full
              dashboard width, with the category split and alerts below. */}
          <DashboardTrendChart series={activity.series} />
          <div className="grid gap-4 lg:grid-cols-2">
            <DashboardCategoryChart
              categories={activity.categories}
              partial={activity.categories_partial}
            />
            <DashboardAlerts overview={overview} threshold={threshold} />
          </div>
        </>
      ) : loading ? (
        <>
          <TrendChartSkeleton />
          <div className="grid gap-4 lg:grid-cols-2">
            <CategoryChartSkeleton />
            <DashboardAlerts overview={overview} threshold={threshold} />
          </div>
        </>
      ) : (
        <DashboardAlerts overview={overview} threshold={threshold} />
      )}
    </section>
  )
}
