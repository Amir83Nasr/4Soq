"use client"

import Link from "next/link"
import { useCallback, useEffect, useState } from "react"

import { PageHeader } from "@workspace/ui/layout/page-header"
import { EmptyState, ErrorState } from "@workspace/ui/feedback/state"
import { Button, buttonVariants } from "@workspace/ui/primitives/button"
import { Card, CardContent, CardHeader } from "@workspace/ui/primitives/card"
import { Skeleton } from "@workspace/ui/primitives/skeleton"
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@workspace/ui/primitives/tabs"

import {
  api,
  ApiRequestError,
  GENERIC_ERROR_MESSAGE,
  type CatalogSection,
  type CompetitorSyncStatus,
  type DashboardActivity,
  type DashboardOverview,
  type SyncStatus,
} from "@/lib/api"
import { leaveToLogin } from "@/lib/auth-navigation"
import { DEFAULT_LOW_STOCK_THRESHOLD } from "@/lib/inventory"
import { useSession } from "@/components/auth/session-provider"
import {
  CategoryChartSkeleton,
  DashboardActivitySection,
  TrendChartSkeleton,
} from "./dashboard-activity"
import { CatalogBreakdown } from "./dashboard-catalog"
import { DashboardKpis } from "./dashboard-kpis"
import { SyncStatusCards } from "./dashboard-sync-cards"

function AlertCardsSkeleton() {
  return (
    <Card aria-hidden="true">
      <CardHeader>
        <Skeleton className="h-5 w-40" />
      </CardHeader>
      <CardContent className="grid gap-3 sm:grid-cols-2">
        {Array.from({ length: 2 }, (_, i) => (
          <div
            key={i}
            className="flex items-start gap-3 rounded-2xl border border-border/70 bg-muted/20 p-3.5"
          >
            <Skeleton className="size-9 shrink-0 rounded-xl" />
            <div className="flex flex-1 flex-col gap-1.5">
              <Skeleton className="h-5 w-28" />
              <Skeleton className="h-4 w-36" />
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

/**
 * Page skeleton mirroring the loaded layout (tab row, toolbar row, KPIs,
 * trend chart, then category split + alerts) so nothing shifts on load.
 */
function DashboardSkeleton() {
  return (
    <div className="flex flex-col gap-2">
      <Skeleton className="h-9 w-64 rounded-2xl" />
      <div className="flex flex-col gap-4 pt-2">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <Skeleton className="h-4 w-60" />
          <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
            <Skeleton className="h-11 flex-1 rounded-xl sm:h-8 sm:w-40 sm:flex-none" />
            <Skeleton className="h-11 flex-1 rounded-xl sm:h-8 sm:w-28 sm:flex-none" />
            <Skeleton className="h-11 flex-1 rounded-xl sm:h-8 sm:w-40 sm:flex-none" />
          </div>
        </div>
        <div className="grid gap-2.5 sm:grid-cols-3">
          {Array.from({ length: 3 }, (_, i) => (
            <Card key={i}>
              <CardContent className="flex flex-col gap-1 px-4 py-3.5 sm:px-5 sm:py-4">
                <Skeleton className="h-5 w-20" />
                <Skeleton className="h-8 w-32" />
                <Skeleton className="h-4 w-24" />
              </CardContent>
            </Card>
          ))}
        </div>
        <TrendChartSkeleton />
        <div className="grid gap-4 lg:grid-cols-2">
          <CategoryChartSkeleton />
          <AlertCardsSkeleton />
        </div>
      </div>
    </div>
  )
}

export function DashboardView() {
  const { canManage } = useSession()
  const [overview, setOverview] = useState<DashboardOverview | null>(null)
  const [breakdown, setBreakdown] = useState<CatalogSection[] | null>(null)
  const [parsina, setParsina] = useState<SyncStatus | null>(null)
  const [competitor, setCompetitor] = useState<CompetitorSyncStatus | null>(
    null
  )
  const [threshold, setThreshold] = useState(DEFAULT_LOW_STOCK_THRESHOLD)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [initialActivity, setInitialActivity] =
    useState<DashboardActivity | null>(null)

  const goLogin = useCallback(() => {
    leaveToLogin()
  }, [])

  useEffect(() => {
    let cancelled = false
    setError(null)
    const fail = (err: unknown) => {
      if (cancelled) return
      if (err instanceof ApiRequestError && err.status === 401) {
        goLogin()
        return
      }
      setError(
        err instanceof ApiRequestError ? err.message : GENERIC_ERROR_MESSAGE
      )
    }
    // Warm the chart chunks while the requests are in flight.
    void import("./dashboard-trend-chart")
    void import("./dashboard-category-chart")
    // Activity for the default period loads in parallel with the summary, and
    // the page waits for both before leaving the skeleton so the activity tab
    // mounts with its data already available (no second flash or shift).
    // Sync statuses are only needed by the second tab, so they load
    // independently and never block the dashboard.
    const activityRequest = api.dashboardActivity("7_days").catch(() => null)
    // Settings load in parallel with the summary. The summary uses the
    // default threshold first and refetches only when the stored low-stock
    // threshold differs, avoiding a serial first RTT.
    Promise.all([
      api.settings().catch(() => null),
      api.dashboardSummary(DEFAULT_LOW_STOCK_THRESHOLD),
      activityRequest,
    ])
      .then(async ([settings, initialSummary, activityData]) => {
        const next =
          settings && Number.isFinite(settings.low_stock_threshold)
            ? Math.max(0, Math.floor(settings.low_stock_threshold))
            : DEFAULT_LOW_STOCK_THRESHOLD
        if (cancelled) return
        setThreshold(next)
        const summary =
          next === DEFAULT_LOW_STOCK_THRESHOLD
            ? initialSummary
            : await api.dashboardSummary(next)
        if (cancelled) return
        setInitialActivity(activityData)
        setOverview(summary.overview)
        setBreakdown(summary.overview.total > 0 ? summary.catalog : null)
      })
      .catch(fail)
    // Sync health degrades gracefully — a failed status read hides that
    // source instead of failing the whole dashboard.
    api.parsinaStatus().then(
      (data) => {
        if (!cancelled) setParsina(data)
      },
      () => undefined
    )
    api.competitorStatus().then(
      (data) => {
        if (!cancelled) setCompetitor(data)
      },
      () => undefined
    )
    return () => {
      cancelled = true
    }
  }, [goLogin, reloadKey])

  return (
    <>
      <PageHeader
        title="داشبورد"
        subtitle="نمای لحظه‌ای فروش، خرید و موجودی فروشگاه"
      />
      {error ? (
        <ErrorState
          title="خطا در بارگذاری داشبورد"
          hint={error}
          action={
            <Button
              onClick={() => setReloadKey((v) => v + 1)}
              className="h-11 md:h-8"
            >
              تلاش مجدد
            </Button>
          }
        />
      ) : overview === null ? (
        <DashboardSkeleton />
      ) : overview.total === 0 ? (
        <EmptyState
          title="کالایی ثبت نشده است"
          hint="پس از همگام‌سازی با پارسینا، آمار موجودی در این بخش نمایش داده می‌شود."
          action={
            <Link
              href="/products"
              className={buttonVariants({
                variant: "outline",
                className: "h-11 md:h-8",
              })}
            >
              مشاهده محصولات
            </Link>
          }
        />
      ) : (
        <Tabs defaultValue="activity">
          <TabsList aria-label="بخش‌های داشبورد">
            <TabsTrigger value="activity">خرید و فروش</TabsTrigger>
            <TabsTrigger value="store">وضعیت کالا‌ها</TabsTrigger>
          </TabsList>
          <TabsContent value="activity" className="pt-2">
            <DashboardActivitySection
              overview={overview}
              threshold={threshold}
              canManage={canManage}
              breakdown={breakdown ?? []}
              initialActivity={initialActivity}
            />
          </TabsContent>
          <TabsContent value="store" className="flex flex-col gap-4 pt-2">
            <p className="text-xs text-muted-foreground">
              آمار موجودی، همگام‌سازی و ترکیب بخش‌ها
            </p>
            <SyncStatusCards
              parsina={parsina}
              competitor={competitor}
              canManage={canManage}
              onSynced={() => setReloadKey((v) => v + 1)}
            />
            <DashboardKpis overview={overview} threshold={threshold} />
            {breakdown && breakdown.some((s) => s.items > 0) ? (
              <CatalogBreakdown sections={breakdown} />
            ) : null}
          </TabsContent>
        </Tabs>
      )}
    </>
  )
}
