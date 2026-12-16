"use client"

import dynamic from "next/dynamic"
import { useCallback, useEffect, useMemo, useState } from "react"
import { ChevronDown, Download } from "lucide-react"
import { EmptyState, ErrorState } from "@workspace/ui/feedback/state"
import { PageHeader } from "@workspace/ui/layout/page-header"
import { Badge } from "@workspace/ui/primitives/badge"
import { Button } from "@workspace/ui/primitives/button"
import { Card, CardContent } from "@workspace/ui/primitives/card"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@workspace/ui/primitives/collapsible"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/primitives/select"
import { Skeleton } from "@workspace/ui/primitives/skeleton"
import { Spinner } from "@workspace/ui/primitives/spinner"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@workspace/ui/primitives/table"
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@workspace/ui/primitives/tabs"
import { toast } from "@workspace/ui/primitives/sonner"
import {
  formatJalaliParts,
  toJalaliPartsUtc,
  type JalaliParts,
} from "@workspace/ui/lib/jalali"
import { toPersianDigits } from "@workspace/ui/lib/number"
import { PersianNumber } from "@workspace/ui/persian/persian-number"
import { Price } from "@workspace/ui/persian/price"
import {
  ApiRequestError,
  GENERIC_ERROR_MESSAGE,
  api,
  type CardexPeriodKey,
  type ReportFilters,
  type ReportKind,
  type ReportOut,
  type ReportView,
  type TopGroup,
} from "@/lib/api"
import { leaveToLogin } from "@/lib/auth-navigation"
import { downloadFile } from "@/lib/download"
import {
  FALLBACK_PERIODS,
  PeriodRangePicker,
  type CustomRange,
} from "@/components/reports/period-range-picker"
import { useSession } from "@/components/auth/session-provider"
import { TOP_GROUPS, isTopGroup } from "@/lib/top-groups"
import {
  DataTableToolbar,
  SearchInput,
} from "@/components/data/data-table-toolbar"
import { ReportAIAnalysis } from "./report-ai-analysis"
const ReportBreakdownChart = dynamic(
  () => import("./report-breakdown-chart").then((m) => m.ReportBreakdownChart),
  { ssr: false }
)
import { ReportsMobileFilters } from "./reports-mobile-filters"
const SEARCH_DEBOUNCE_MS = 400

function isoDayToJalali(iso: string): JalaliParts {
  return toJalaliPartsUtc(new Date(`${iso}T00:00:00Z`))
}

function reportError(error: unknown): string {
  return error instanceof ApiRequestError
    ? error.message
    : GENERIC_ERROR_MESSAGE
}

function ReportSkeleton() {
  return (
    <div
      role="status"
      aria-label="در حال بارگذاری گزارش…"
      className="space-y-4"
    >
      <span className="sr-only">در حال بارگذاری گزارش…</span>
      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((index) => (
          <Skeleton key={index} className="h-24 rounded-2xl" />
        ))}
      </div>
      <Skeleton className="h-12 w-64 max-w-full" />
      <Skeleton className="h-72 rounded-2xl" />
    </div>
  )
}

function KpiCard({
  label,
  value,
  hint,
}: {
  label: string
  value: React.ReactNode
  hint?: string
}) {
  return (
    <Card>
      <CardContent className="flex flex-col gap-1 px-4 py-3.5 sm:px-5 sm:py-4">
        <p className="text-sm text-muted-foreground">{label}</p>
        <div className="text-xl font-bold sm:text-2xl">{value}</div>
        {hint ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
      </CardContent>
    </Card>
  )
}

/** One invoice header with its product lines — each invoice collapses independently and starts closed. */
function InvoiceTable({ report }: { report: ReportOut }) {
  return (
    <div className="space-y-3">
      {report.invoices.map((invoice) => (
        <Collapsible
          key={invoice.id}
          defaultOpen={false}
          className="overflow-hidden rounded-2xl border bg-card"
        >
          <CollapsibleTrigger className="flex w-full cursor-pointer flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-start transition-colors hover:bg-muted/40 focus-visible:outline-1 focus-visible:outline-ring data-panel-open:border-b md:px-4">
            <div className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
              <ChevronDown
                className="size-4 shrink-0 text-muted-foreground transition-transform duration-200 group-data-panel-open/collapsible:rotate-180"
                aria-hidden="true"
              />
              <span className="font-semibold">
                فاکتور{" "}
                {invoice.number !== null ? (
                  <PersianNumber value={invoice.number} />
                ) : (
                  "—"
                )}
              </span>
              {invoice.date ? (
                <span className="text-xs text-muted-foreground">
                  {formatJalaliParts(isoDayToJalali(invoice.date))}
                </span>
              ) : null}
              {invoice.counterparty ? (
                <span className="text-xs text-muted-foreground">
                  {invoice.counterparty}
                </span>
              ) : null}
              {invoice.sale_type_title ? (
                <Badge variant="secondary">
                  {toPersianDigits(invoice.sale_type_title)}
                </Badge>
              ) : null}
            </div>
            <Price value={invoice.amount} className="text-sm font-semibold" />
          </CollapsibleTrigger>
          <CollapsibleContent className="transition-[height] duration-200 ease-out data-ending-style:h-0 data-starting-style:h-0 data-open:h-(--collapsible-panel-height)">
            {/* Fixed layout so every invoice card uses the same column widths. */}
            {invoice.lines.length > 0 ? (
              <Table
                containerClassName="rounded-none border-0"
                className="min-w-140 table-fixed"
              >
                <TableHeader>
                  <TableRow>
                    <TableHead>کالا</TableHead>
                    <TableHead className="w-28 text-center">کد کالا</TableHead>
                    <TableHead className="w-20 text-center">تعداد</TableHead>
                    <TableHead className="w-40 text-center">مبلغ</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {invoice.lines.map((line, index) => (
                    <TableRow key={`${invoice.id}-${index}`}>
                      <TableCell className="whitespace-normal">
                        {line.name}
                      </TableCell>
                      <TableCell className="text-center text-xs">
                        <span dir="ltr">{line.sku ?? "—"}</span>
                      </TableCell>
                      <TableCell className="text-center">
                        <PersianNumber value={line.quantity} />
                      </TableCell>
                      <TableCell className="text-center">
                        <Price value={line.amount} />
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : (
              <p className="px-4 py-3 text-xs text-muted-foreground">
                جزئیات اقلام این فاکتور در دسترس نیست.
              </p>
            )}
          </CollapsibleContent>
        </Collapsible>
      ))}
    </div>
  )
}

function ProductTable({ report }: { report: ReportOut }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>کالا</TableHead>
          <TableHead className="text-center">کد کالا</TableHead>
          <TableHead>
            {report.kind === "sale" ? "تعداد فروخته‌شده" : "تعداد خریداری‌شده"}
          </TableHead>
          <TableHead>مبلغ</TableHead>
          <TableHead>تعداد فاکتور</TableHead>
          <TableHead>سهم مبلغ</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {report.products.map((product, index) => (
          <TableRow key={`${product.sku ?? "row"}-${index}`}>
            <TableCell className="whitespace-normal">{product.name}</TableCell>
            <TableCell className="text-center text-xs">
              <span dir="ltr">{product.sku ?? "—"}</span>
            </TableCell>
            <TableCell>
              <PersianNumber value={product.quantity} />
            </TableCell>
            <TableCell>
              <Price value={product.amount} />
            </TableCell>
            <TableCell>
              <PersianNumber value={product.invoice_count} />
            </TableCell>
            <TableCell>
              <PersianNumber value={product.share_percent} />٪
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

/** The sales or purchase report page: filters, totals, and two table views. */
export function ReportDetail({
  kind,
  initialSaleTypeId = null,
}: {
  kind: ReportKind
  /** Deep link from the sales plans table; pre-applies the type filter. */
  initialSaleTypeId?: number | null
}) {
  const { canManage } = useSession()
  const noun = kind === "sale" ? "فروش" : "خرید"

  const [period, setPeriod] = useState<CardexPeriodKey>("30_days")
  const [customRange, setCustomRange] = useState<CustomRange | null>(null)
  const [saleTypeId, setSaleTypeId] = useState<number | null>(initialSaleTypeId)
  const [topGroup, setTopGroup] = useState<TopGroup | null>(null)
  const [query, setQuery] = useState("")
  const [debouncedQuery, setDebouncedQuery] = useState("")
  // Purchases are usually reviewed per product; sales per invoice.
  const [view, setView] = useState<ReportView>(
    kind === "purchase" ? "product" : "invoice"
  )
  const [report, setReport] = useState<ReportOut | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [exporting, setExporting] = useState(false)

  const goLogin = useCallback(() => leaveToLogin(), [])

  useEffect(() => {
    const t = setTimeout(
      () => setDebouncedQuery(query.trim()),
      SEARCH_DEBOUNCE_MS
    )
    return () => clearTimeout(t)
  }, [query])

  const filters = useMemo<ReportFilters>(
    () => ({
      period,
      from_date: period === "custom" ? customRange?.from : undefined,
      to_date: period === "custom" ? customRange?.to : undefined,
      sale_type_id: saleTypeId ?? undefined,
      top_group: topGroup ?? undefined,
      q: debouncedQuery,
      view,
    }),
    [period, customRange, saleTypeId, topGroup, debouncedQuery, view]
  )

  useEffect(() => {
    if (period === "custom" && customRange === null) return
    let cancelled = false
    const controller = new AbortController()
    setLoading(true)
    setError(null)
    api
      .report(kind, filters, controller.signal)
      .then((data) => {
        if (!cancelled) setReport(data)
      })
      .catch((err: unknown) => {
        if (cancelled) return
        if (err instanceof DOMException && err.name === "AbortError") return
        if (err instanceof ApiRequestError && err.status === 401) {
          goLogin()
          return
        }
        setError(reportError(err))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
      controller.abort()
    }
  }, [kind, filters, period, customRange, reloadKey, goLogin])

  const periods = report?.periods?.length ? report.periods : FALLBACK_PERIODS
  const refreshing = loading && report !== null
  // Keep the active tab paired with the loaded payload so switching tabs waits
  // for the new view instead of flashing an empty state from stale data.
  const displayedView = report?.view ?? view

  function clearFilters() {
    setQuery("")
    setDebouncedQuery("")
    setSaleTypeId(null)
    setTopGroup(null)
    setCustomRange(null)
    setPeriod("30_days")
  }

  async function exportExcel() {
    setExporting(true)
    try {
      await downloadFile(
        api.reportExportUrl(kind, filters),
        kind === "sale" ? "sales-report.xlsx" : "purchase-report.xlsx",
        {
          onUnauthorized: goLogin,
        }
      )
    } catch (err: unknown) {
      if (err instanceof ApiRequestError && err.status === 401) return
      toast.error(
        err instanceof ApiRequestError
          ? err.message
          : "دانلود خروجی ناموفق بود. دوباره تلاش کنید."
      )
    } finally {
      setExporting(false)
    }
  }

  const totals = report?.totals
  const hasFilters =
    query.trim() !== "" ||
    period !== "30_days" ||
    saleTypeId !== null ||
    topGroup !== null
  const activeFilterCount =
    (query.trim() !== "" ? 1 : 0) +
    (period !== "30_days" ? 1 : 0) +
    (saleTypeId !== null ? 1 : 0) +
    (topGroup !== null ? 1 : 0)

  const filterControls = (
    <>
      <PeriodRangePicker
        periods={periods}
        period={period}
        onPeriodChange={setPeriod}
        customRange={customRange}
        onCustomRangeChange={setCustomRange}
        fallbackFrom={report?.from_date ?? null}
        fallbackTo={report?.to_date ?? null}
        defaultPeriod="30_days"
        ariaLabel={`بازه زمانی گزارش ${noun}`}
        triggerClassName="w-full sm:w-44"
      />

      <Select
        value={topGroup ?? "all"}
        onValueChange={(value) => setTopGroup(isTopGroup(value) ? value : null)}
      >
        <SelectTrigger className="w-full sm:w-44" aria-label="فیلتر دسته‌بندی">
          <SelectValue>
            {(value: string | null) =>
              value === null || value === "all" ? "همه دسته‌بندی‌ها" : value
            }
          </SelectValue>
        </SelectTrigger>
        <SelectContent align="start">
          <SelectItem value="all">همه دسته‌بندی‌ها</SelectItem>
          {TOP_GROUPS.map((group) => (
            <SelectItem key={group} value={group}>
              {group}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      {kind === "sale" && report?.sale_types?.length ? (
        <Select
          value={saleTypeId === null ? "all" : String(saleTypeId)}
          onValueChange={(value) =>
            setSaleTypeId(value === "all" ? null : Number(value))
          }
        >
          <SelectTrigger className="w-full sm:w-44" aria-label="نوع فروش">
            <SelectValue>
              {(value: string | null) => {
                const selected = report.sale_types.find(
                  (item) => String(item.id) === value
                )
                return value === null || value === "all" || !selected
                  ? "همه انواع فروش"
                  : toPersianDigits(selected.title)
              }}
            </SelectValue>
          </SelectTrigger>
          <SelectContent align="start">
            <SelectItem value="all">همه انواع فروش</SelectItem>
            {report.sale_types.map((item) => (
              <SelectItem key={item.id} value={String(item.id)}>
                {toPersianDigits(item.title)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : null}
    </>
  )

  return (
    <>
      <PageHeader
        title={`گزارش ${noun}`}
        subtitle={`فاکتورهای ${noun} ثبت‌شده در پارسینا، با تفکیک فاکتور و کالا`}
        actions={
          <>
            <ReportAIAnalysis
              canManage={canManage}
              kind={kind}
              filters={filters}
              dateRange={
                report ? { from: report.from_date, to: report.to_date } : null
              }
            />
            <Button
              type="button"
              variant="outline"
              onClick={() => void exportExcel()}
              disabled={exporting}
              className="h-11 gap-2 md:h-8"
            >
              {exporting ? (
                <Spinner active />
              ) : (
                <Download className="size-4" aria-hidden="true" />
              )}
              خروجی اکسل
            </Button>
          </>
        }
      />

      <div className="md:hidden">
        <ReportsMobileFilters
          noun={noun}
          q={query}
          onQ={setQuery}
          hasFilters={hasFilters}
          activeCount={activeFilterCount}
          onClear={clearFilters}
        >
          {filterControls}
        </ReportsMobileFilters>
        {refreshing ? (
          <p
            role="status"
            className="mt-2 flex items-center gap-1.5 text-xs text-muted-foreground"
          >
            <Spinner active className="size-3.5" />
            در حال به‌روزرسانی…
          </p>
        ) : null}
      </div>

      <div className="hidden md:block">
        <DataTableToolbar>
          <SearchInput
            value={query}
            onChange={setQuery}
            placeholder="جست‌وجوی فاکتور، طرف حساب یا کالا"
            aria-label={`جست‌وجو در گزارش ${noun}`}
            className="max-md:h-11"
          />

          {filterControls}

          {refreshing ? (
            <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Spinner active className="size-3.5" />
              در حال به‌روزرسانی…
            </span>
          ) : null}

          {hasFilters ? (
            <Button
              variant="outline"
              size="sm"
              onClick={clearFilters}
              className="max-md:h-11 max-md:w-full"
            >
              پاک‌سازی فیلتر‌ها
            </Button>
          ) : null}
        </DataTableToolbar>
      </div>

      {error && report === null ? (
        <ErrorState
          title={`خطا در بارگذاری گزارش ${noun}`}
          hint={error}
          action={
            <Button onClick={() => setReloadKey((value) => value + 1)}>
              تلاش مجدد
            </Button>
          }
        />
      ) : report === null ? (
        <ReportSkeleton />
      ) : (
        <>
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            <KpiCard
              label={`مبلغ ${noun}`}
              value={<Price value={totals?.amount ?? 0} />}
            />
            <KpiCard
              label={
                kind === "sale"
                  ? "تعداد اقلام فروخته‌شده"
                  : "تعداد اقلام خریداری‌شده"
              }
              value={<PersianNumber value={totals?.quantity ?? 0} />}
              hint="مجموع تعداد اقلام همه فاکتورها"
            />
            <KpiCard
              label="تنوع کالا"
              value={<PersianNumber value={totals?.product_count ?? 0} />}
              hint="تعداد کالا‌های متمایز"
            />
            <KpiCard
              label="تعداد فاکتور"
              value={<PersianNumber value={totals?.invoice_count ?? 0} />}
              hint="فاکتورهای یکتا"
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

          {report.configured === false ? (
            <p className="rounded-2xl border border-border/70 bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
              اتصال پارسینا برای نمایش گزارش {noun} تنظیم نشده است.
            </p>
          ) : report.partial ? (
            <p className="rounded-2xl border border-border/70 bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
              {topGroup === null
                ? "جزئیات اقلام بخشی از فاکتورها خوانده نشده است؛ جمع مبلغ بر اساس سرجمع فاکتورها و جدول کالا‌ها بر اساس اقلام خوانده‌شده است."
                : "جزئیات اقلام بخشی از فاکتورها خوانده نشده است؛ گزارش دسته‌بندی فقط بر اساس اقلام خوانده‌شده است."}
            </p>
          ) : null}

          <ReportBreakdownChart kind={kind} rows={report.breakdown} />

          <Tabs
            value={displayedView}
            onValueChange={(value) => {
              const next = value as ReportView
              if (next !== view) setView(next)
            }}
          >
            <TabsList aria-label="نحوه نمایش گزارش">
              <TabsTrigger value="invoice">بر اساس فاکتور</TabsTrigger>
              <TabsTrigger value="product">بر اساس کالا</TabsTrigger>
            </TabsList>
            <TabsContent value="invoice">
              {report.invoices.length === 0 ? (
                <EmptyState
                  title={`${noun}ی در این بازه ثبت نشده است`}
                  hint="بازه زمانی یا فیلتر‌ها را تغییر دهید."
                />
              ) : (
                <InvoiceTable report={report} />
              )}
            </TabsContent>
            <TabsContent value="product">
              {report.products.length === 0 ? (
                <EmptyState
                  title="کالایی در این بازه ثبت نشده است"
                  hint="بازه زمانی یا فیلتر‌ها را تغییر دهید."
                />
              ) : (
                <ProductTable report={report} />
              )}
            </TabsContent>
          </Tabs>
        </>
      )}
    </>
  )
}
