import { memo, useCallback, useMemo } from "react"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@workspace/ui/primitives/table"
import { TablePagination } from "@workspace/ui/primitives/pagination"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/primitives/select"
import { Button } from "@workspace/ui/primitives/button"
import { EmptyState } from "@workspace/ui/feedback/state"
import { Price } from "@workspace/ui/persian/price"
import { PersianNumber } from "@workspace/ui/persian/persian-number"
import {
  formatPersianNumber,
  formatPersianPercent,
  isZeroPercent,
} from "@workspace/ui/lib/number"
import { cn } from "@workspace/ui/lib/utils"
import { Skeleton } from "@workspace/ui/primitives/skeleton"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@workspace/ui/primitives/tooltip"
import { CircleAlert, PackageSearch, Pin, RefreshCw } from "lucide-react"
import { StockCell } from "@/components/data/products-stock-cell"
import {
  competitorEmptyHint,
  competitorEmptyMessage,
  competitorForRow,
  showsCompetitorPrice,
  STORE_MARKET_LABELS,
  type CompetitorMarket,
} from "@/lib/competitor-price"
import { toTomanAmount } from "@/lib/money"
import type {
  ProductOut,
  ProductPage,
  ProductSort,
  ProductTableColumn,
} from "@/lib/api"
import {
  DEFAULT_PRODUCT_TABLE_COLUMNS,
  PRODUCT_TABLE_COLUMNS,
  productTableMinWidth,
} from "@/lib/product-table-columns"
import {
  applyPriceBounds,
  suggestedPriceFor,
  suggestedPriceFromDailyChange,
  type SuggestedPriceWeights,
} from "@/lib/suggested-price"
import { brandOf } from "@/lib/top-groups"
import { useWindowedRows, initialRowWindow } from "./use-windowed-rows"

import { PAGE_SIZE_OPTIONS } from "@/components/settings/page-size-settings"

interface TableProps {
  page: ProductPage | null
  threshold: number
  pageNum: number
  totalPages: number
  pageSize: number
  showPageSize: boolean
  hasFilters: boolean
  sort: ProductSort
  market: CompetitorMarket
  weights: SuggestedPriceWeights
  visibleColumns?: readonly ProductTableColumn[]
  onSelect: (item: ProductOut) => void
  onPageChange: (p: number) => void
  onPageSize: (n: number) => void
}

// اختلاف درصد قیمت ما نسبت به رقیب: مثبت یعنی گران‌تر از رقیب.
function diffPercent(ours: number, theirs: number | null): number | null {
  if (theirs === null || theirs <= 0 || ours <= 0) return null
  return ((ours - theirs) / theirs) * 100
}

// Empty competitor cells carry a short label plus a longer reason on hover.
// A shadcn tooltip keeps the wording consistent with the rest of the UI and
// inherits the same hover delay as the theme/sidebar tooltips.
function HintedCellText({
  children,
  hint,
}: {
  children: React.ReactNode
  hint?: string
}) {
  if (!hint)
    return <span className="text-xs text-muted-foreground">{children}</span>

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <span className="cursor-help text-xs text-muted-foreground">
            {children}
          </span>
        }
      />
      <TooltipContent side="top">{hint}</TooltipContent>
    </Tooltip>
  )
}

// Shared by the data, skeleton and error rows so the column layout never shifts.
// The competitor store is picked in the toolbar filters; the header only
// labels which store the column currently shows.
function ProductsTableHead(props: {
  market?: CompetitorMarket
  columns?: readonly ProductTableColumn[]
}) {
  const { market = "best", columns = DEFAULT_PRODUCT_TABLE_COLUMNS } = props
  const shown = new Set(columns)
  const marketLabel = STORE_MARKET_LABELS[market]
  return (
    <>
      <colgroup>
        {PRODUCT_TABLE_COLUMNS.filter((column) => shown.has(column.id)).map(
          (column) => (
            <col key={column.id} className={column.widthClass} />
          )
        )}
      </colgroup>
      <TableHeader>
        <TableRow>
          {shown.has("row") ? (
            <TableHead scope="col" className="text-center">
              ردیف
            </TableHead>
          ) : null}
          {shown.has("name") ? <TableHead scope="col">نام</TableHead> : null}
          {shown.has("sku") ? (
            <TableHead scope="col" className="text-center">
              کد
            </TableHead>
          ) : null}
          {shown.has("category") ? (
            <TableHead scope="col">دسته‌بندی</TableHead>
          ) : null}
          {shown.has("brand") ? <TableHead scope="col">برند</TableHead> : null}
          {shown.has("price") ? (
            <TableHead scope="col" className="text-center">
              قیمت
            </TableHead>
          ) : null}
          {shown.has("price_diff") ? (
            <TableHead scope="col" className="text-center">
              اختلاف قیمت با رقبا
            </TableHead>
          ) : null}
          {shown.has("competitor_price") ? (
            <TableHead scope="col" className="text-center">
              <span className="inline-flex flex-col items-center gap-0.5">
                <span>قیمت رقبا</span>
                <span className="text-[11px] font-normal text-muted-foreground">
                  {marketLabel}
                </span>
              </span>
            </TableHead>
          ) : null}
          {shown.has("suggested_price_change") ? (
            <TableHead scope="col" className="text-center">
              تغییرات قیمت رقبا
            </TableHead>
          ) : null}
          {shown.has("suggested_price") ? (
            <TableHead scope="col" className="text-center">
              قیمت پیشنهادی
            </TableHead>
          ) : null}
          {shown.has("stock") ? (
            <TableHead scope="col" className="text-center">
              موجودی
            </TableHead>
          ) : null}
          {shown.has("unit") ? (
            <TableHead scope="col" className="text-center">
              واحد
            </TableHead>
          ) : null}
        </TableRow>
      </TableHeader>
    </>
  )
}

function ProductTableSkeleton({
  columns = DEFAULT_PRODUCT_TABLE_COLUMNS,
}: {
  columns?: readonly ProductTableColumn[]
}) {
  const shown = new Set(columns)
  const visibleColumns = PRODUCT_TABLE_COLUMNS.filter((column) =>
    shown.has(column.id)
  )
  return (
    <div aria-label="در حال بارگذاری">
      {/* The skeleton keeps the data table's column widths so the layout does
          not shift when the rows arrive. On narrower viewports that makes the
          table wider than the card; clip the overflow instead of turning the
          placeholder into a horizontally scrollable region. Use `hidden` rather
          than `clip`: `overflow: clip` ignores the container's border-radius,
          so the header background would square off the rounded corners. */}
      <Table
        className="table-fixed"
        containerClassName="overflow-x-hidden"
        style={{ minWidth: productTableMinWidth(columns) }}
      >
        <ProductsTableHead columns={columns} />
        <TableBody>
          {Array.from({ length: 13 }).map((_, i) => (
            <TableRow key={i}>
              {visibleColumns.map((column) => (
                <TableCell
                  key={column.id}
                  className={column.center ? "text-center" : ""}
                >
                  <Skeleton
                    className={column.center ? "mx-auto h-4 w-20" : "h-4 w-20"}
                  />
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

// Pinned marker painted on the first cell instead of the row: a collapsed
// `border-s` on <tr> widens the table by half the border and leaves a sliver
// of gap beside the header. The pseudo-element is paint-only and logical.
const PINNED_ROW_CLASS =
  "[&>td:first-child]:relative [&>td:first-child]:before:absolute [&>td:first-child]:before:inset-y-0 [&>td:first-child]:before:start-0 [&>td:first-child]:before:w-[3px] [&>td:first-child]:before:bg-primary [&>td:first-child]:before:content-['']"

// Zero-height-tolerant spacer for windowed rows (see useWindowedRows).
function SpacerRow({ height, colSpan }: { height: number; colSpan: number }) {
  return (
    <TableRow aria-hidden="true" className="border-0 hover:bg-transparent">
      <TableCell
        colSpan={colSpan}
        className="h-auto p-0"
        style={{ height, border: 0 }}
      />
    </TableRow>
  )
}

function buildRowEntries(items: ProductOut[]): {
  key: number
  item: ProductOut
  index: number
}[] {
  return items.map((item, index) => ({ key: item.id, item, index }))
}

export const ProductsTable = memo(function ProductsTable(props: TableProps) {
  const {
    page,
    threshold,
    pageNum,
    totalPages,
    pageSize,
    showPageSize,
    hasFilters,
    market,
    weights,
    visibleColumns = DEFAULT_PRODUCT_TABLE_COLUMNS,
    onSelect,
    onPageChange,
    onPageSize,
  } = props
  const shown = new Set(visibleColumns)
  const columnCount = visibleColumns.length
  const marketLabel = STORE_MARKET_LABELS[market]
  const entries = useMemo(
    () => buildRowEntries(page?.items ?? []),
    [page?.items]
  )
  const keyAt = useCallback((i: number) => entries[i]?.key ?? i, [entries])
  // Windowed rendering (hooks before the early returns below): in "show all"
  // mode the whole catalog would otherwise stay mounted and every sidebar
  // toggle / theme flip would reflow thousands of rows.
  const { bodyRef, observeRow, win } = useWindowedRows(entries.length, keyAt)
  if (!page) return <ProductTableSkeleton columns={visibleColumns} />
  if (page.items.length === 0) {
    return (
      <EmptyState
        title={
          hasFilters ? "محصولی با این فیلتر‌ها یافت نشد" : "محصولی ثبت نشده است"
        }
        hint={
          hasFilters
            ? "فیلتر‌ها را تغییر دهید یا پاک کنید."
            : "پس از همگام‌سازی کالا‌ها، محصولات اینجا نمایش داده می‌شوند."
        }
        icon={<PackageSearch className="size-10 text-muted-foreground" />}
      />
    )
  }
  // The window lags one frame behind a fresh fetch (new count, old window):
  // fall back to the deterministic initial window so the table never
  // flashes blank. The mount/scroll effects correct it right after.
  const count = entries.length
  const renderWin =
    win.end > count || (win.end === 0 && count > 0)
      ? initialRowWindow(count)
      : win
  return (
    <div className="space-y-6">
      {pageSize === 0 && page.total > page.items.length ? (
        <p className="text-sm text-muted-foreground" role="status">
          {`از ${formatPersianNumber(page.total)} کالا، ${formatPersianNumber(page.items.length)} ردیف اول نمایش داده شد. برای دیدن بقیه از صفحه‌بندی یا فیلتر استفاده کنید.`}
        </p>
      ) : null}
      <Table
        className="table-fixed"
        style={{ minWidth: productTableMinWidth(visibleColumns) }}
        aria-rowcount={page.items.length + 1}
      >
        <ProductsTableHead market={market} columns={visibleColumns} />
        <TableBody ref={bodyRef}>
          {renderWin.topPad > 0 ? (
            <SpacerRow height={renderWin.topPad} colSpan={columnCount} />
          ) : null}
          {entries.slice(renderWin.start, renderWin.end).map((entry, k) => {
            const entryIndex = renderWin.start + k
            const { item, index: i } = entry
            const rowNumber =
              (page.page > 1
                ? (page.page - 1) * (page.page_size || page.items.length)
                : 0) +
              i +
              1
            const top = item.top_group
            // The formula switch is per product; the category supplies the
            // shared weight and hints which similar-product store to display.
            const exact = item.pricing_mode === "exact_competitor"
            const mode = item.pricing_mode
            const showCompetitorCell = showsCompetitorPrice(market, top)
            const competitor = showCompetitorCell
              ? competitorForRow(item.competitor_prices, market, top)
              : null
            // A link must exist before we can talk about "insufficient data":
            // without one the cell stays a plain dash.
            const hasLink = competitor !== null
            const amount = toTomanAmount(
              competitor?.price ?? null,
              competitor?.currency ?? null
            )
            const pct =
              exact && competitor?.is_fresh === true
                ? diffPercent(item.price, amount)
                : null
            const weight = top ? (weights[top] ?? null) : null
            const rawSuggested =
              competitor?.is_fresh === true
                ? exact
                  ? suggestedPriceFor(item.price, amount, weight)
                  : suggestedPriceFromDailyChange(
                      item.price,
                      competitor?.price_change_percent,
                      weight
                    )
                : null
            const suggested = applyPriceBounds(
              item.price,
              rawSuggested,
              item.allowed_decrease_percent,
              item.allowed_increase_percent
            )
            // Daily change of the competitor price against the previous day.
            const dailyChange = competitor?.price_change_percent ?? null
            return (
              <TableRow
                key={entry.key}
                tabIndex={0}
                aria-rowindex={i + 2}
                aria-label={`باز کردن جزئیات ${item.name}`}
                ref={observeRow(entryIndex)}
                className={cn(
                  "cursor-pointer focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                  item.pinned && PINNED_ROW_CLASS
                )}
                onClick={() => onSelect(item)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault()
                    onSelect(item)
                  }
                }}
              >
                {shown.has("row") ? (
                  <TableCell className="text-center text-sm text-muted-foreground">
                    {item.pinned ? (
                      <Pin
                        className="mx-auto size-4 text-primary"
                        aria-label="پین\u200cشده"
                      />
                    ) : (
                      <PersianNumber value={rowNumber} />
                    )}
                  </TableCell>
                ) : null}
                {shown.has("name") ? (
                  <TableCell className="wrap-break-word whitespace-normal">
                    <span className="text-sm font-medium">{item.name}</span>
                  </TableCell>
                ) : null}
                {shown.has("sku") ? (
                  <TableCell className="text-center text-sm text-muted-foreground">
                    <span
                      dir="ltr"
                      className="inline-block max-w-full truncate align-middle"
                    >
                      {item.sku}
                    </span>
                  </TableCell>
                ) : null}
                {shown.has("category") ? (
                  <TableCell className="text-center text-sm font-medium">
                    {top ?? <span className="text-muted-foreground">—</span>}
                  </TableCell>
                ) : null}
                {shown.has("brand") ? (
                  <TableCell className="whitespace-normal">
                    {brandOf(item.main_group_name, top) ? (
                      <>
                        <span className="block truncate text-sm">
                          {brandOf(item.main_group_name, top)}
                        </span>
                        {item.sub_group_name ? (
                          <span className="block truncate text-xs text-muted-foreground">
                            {item.sub_group_name}
                          </span>
                        ) : null}
                      </>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </TableCell>
                ) : null}
                {shown.has("price") ? (
                  <TableCell className="text-center">
                    <Price value={item.price} />
                  </TableCell>
                ) : null}
                {shown.has("price_diff") ? (
                  <TableCell className="text-center">
                    {!exact || pct === null ? (
                      <span className="text-muted-foreground">—</span>
                    ) : isZeroPercent(pct) ? (
                      <span
                        className="block text-xs text-muted-foreground"
                        title={`${marketLabel}: بدون اختلاف`}
                      >
                        بدون اختلاف
                      </span>
                    ) : (
                      <span
                        className={`block text-xs font-medium ${
                          pct > 0 ? "text-destructive" : "text-success"
                        }`}
                        title={`${marketLabel}: ${formatPersianPercent(pct)} ${pct > 0 ? "گران‌تر" : "ارزان‌تر"} از رقیب`}
                      >
                        {formatPersianPercent(pct)}{" "}
                        {pct > 0 ? "گران‌تر" : "ارزان‌تر"}
                      </span>
                    )}
                  </TableCell>
                ) : null}
                {shown.has("competitor_price") ? (
                  <TableCell className="text-center">
                    {!hasLink || !showCompetitorCell ? (
                      <span className="text-muted-foreground">—</span>
                    ) : !exact ? (
                      <span className="flex flex-col items-center gap-0.5">
                        {market === "best" && competitor ? (
                          <span className="text-[11px] text-muted-foreground">
                            {STORE_MARKET_LABELS[competitor.store]}
                          </span>
                        ) : null}
                        <span className="text-xs text-muted-foreground">
                          {competitorEmptyMessage(mode, "price")}
                        </span>
                      </span>
                    ) : (
                      <>
                        {market === "best" && competitor ? (
                          <span className="mb-0.5 block text-[11px] text-muted-foreground">
                            {STORE_MARKET_LABELS[competitor.store]}
                          </span>
                        ) : null}
                        {competitor?.price === null ||
                        competitor?.price === undefined ||
                        amount === null ||
                        amount === undefined ? (
                          <span className="text-muted-foreground">—</span>
                        ) : (
                          <>
                            <Price value={amount} />
                            {competitor.is_fresh === false ? (
                              <span className="block text-[11px] text-muted-foreground">
                                قدیمی
                              </span>
                            ) : null}
                          </>
                        )}
                      </>
                    )}
                  </TableCell>
                ) : null}
                {shown.has("suggested_price_change") ? (
                  <TableCell className="text-center">
                    {dailyChange === null ? (
                      <HintedCellText
                        hint={
                          !hasLink
                            ? undefined
                            : competitorEmptyHint(
                                item.pricing_mode === "similar_product"
                                  ? "similar_product"
                                  : "exact_competitor",
                                "daily_change"
                              )
                        }
                      >
                        {!hasLink
                          ? "—"
                          : competitorEmptyMessage(mode, "daily_change")}
                      </HintedCellText>
                    ) : Math.round(dailyChange) === 0 ? (
                      <span className="block text-xs text-muted-foreground">
                        بدون تغییر
                      </span>
                    ) : (
                      <span
                        className={`block text-xs font-medium ${
                          dailyChange > 0 ? "text-destructive" : "text-success"
                        }`}
                        title={`تغییر روزانه قیمت رقبا ${formatPersianPercent(dailyChange)} ${dailyChange > 0 ? "افزایش" : "کاهش"} نسبت به روز قبل`}
                      >
                        {formatPersianPercent(dailyChange)}{" "}
                        {dailyChange > 0 ? "افزایش" : "کاهش"}
                      </span>
                    )}
                  </TableCell>
                ) : null}
                {shown.has("suggested_price") ? (
                  <TableCell className="text-center">
                    {suggested === null ? (
                      <HintedCellText
                        hint={
                          !hasLink
                            ? undefined
                            : competitorEmptyHint(
                                item.pricing_mode === "similar_product"
                                  ? "similar_product"
                                  : "exact_competitor",
                                "suggested"
                              )
                        }
                      >
                        {!hasLink
                          ? "—"
                          : competitorEmptyMessage(mode, "suggested")}
                      </HintedCellText>
                    ) : (
                      <Price value={suggested} />
                    )}
                  </TableCell>
                ) : null}
                {shown.has("stock") ? (
                  <TableCell className="text-center">
                    <StockCell value={item.stock} threshold={threshold} />
                  </TableCell>
                ) : null}
                {shown.has("unit") ? (
                  <TableCell className="truncate text-center text-sm">
                    {item.unit_name ?? (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </TableCell>
                ) : null}
              </TableRow>
            )
          })}
          {renderWin.bottomPad > 0 ? (
            <SpacerRow height={renderWin.bottomPad} colSpan={columnCount} />
          ) : null}
        </TableBody>
      </Table>
      <TablePagination
        page={pageNum}
        totalPages={totalPages}
        onPageChange={onPageChange}
      >
        {showPageSize ? (
          <Select
            value={String(pageSize)}
            onValueChange={(v) => onPageSize(Number(v))}
          >
            <SelectTrigger size="sm" aria-label="تعداد محصول در هر صفحه">
              <SelectValue>
                {(value: string | null) =>
                  value ? (
                    Number(value) === 0 ? (
                      <span>نمایش همه محصولات</span>
                    ) : (
                      <span>
                        <PersianNumber value={Number(value)} /> محصول در صفحه
                      </span>
                    )
                  ) : (
                    "تعداد محصول در صفحه"
                  )
                }
              </SelectValue>
            </SelectTrigger>
            <SelectContent align="end">
              {PAGE_SIZE_OPTIONS.map((n) => (
                <SelectItem key={n} value={String(n)}>
                  {n === 0 ? (
                    <span>نمایش همه محصولات</span>
                  ) : (
                    <>
                      <PersianNumber value={n} /> محصول در صفحه
                    </>
                  )}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : null}
      </TablePagination>
    </div>
  )
})

interface TableErrorProps {
  message: string
  onRetry: () => void
  visibleColumns?: readonly ProductTableColumn[]
}

// Error state drawn inside the table itself, so it reads as "this table
// failed to load" instead of a detached card. Content is start-aligned on
// mobile: the table scrolls horizontally there and the start edge is the
// only part guaranteed to be on screen.
export function ProductsTableError({
  message,
  onRetry,
  visibleColumns = DEFAULT_PRODUCT_TABLE_COLUMNS,
}: TableErrorProps) {
  return (
    <Table
      className="table-fixed"
      style={{ minWidth: productTableMinWidth(visibleColumns) }}
    >
      <ProductsTableHead columns={visibleColumns} />
      <TableBody>
        <TableRow className="hover:bg-transparent">
          <TableCell
            colSpan={visibleColumns.length}
            className="whitespace-normal"
          >
            <div
              role="alert"
              className="flex max-w-sm flex-col items-start gap-3 py-8 md:mx-auto md:items-center md:text-center"
            >
              <span className="flex size-10 items-center justify-center rounded-full bg-destructive/10 text-destructive">
                <CircleAlert className="size-5" aria-hidden="true" />
              </span>
              <div className="space-y-1">
                <p className="text-sm font-semibold">خطا در بارگذاری محصولات</p>
                <p className="text-sm text-muted-foreground">{message}</p>
              </div>
              <Button variant="outline" size="sm" onClick={onRetry}>
                <RefreshCw aria-hidden="true" />
                تلاش مجدد
              </Button>
            </div>
          </TableCell>
        </TableRow>
      </TableBody>
    </Table>
  )
}
