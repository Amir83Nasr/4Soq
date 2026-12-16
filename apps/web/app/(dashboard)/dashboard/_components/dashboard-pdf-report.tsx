import { renderToStaticMarkup } from "react-dom/server"

import { formatPersianDateTime } from "@workspace/ui/lib/date"
import {
  formatJalaliParts,
  toJalaliPartsUtc,
  type JalaliParts,
} from "@workspace/ui/lib/jalali"
import { DATE_SEP, formatPersianNumber } from "@workspace/ui/lib/number"
import { PersianNumber } from "@workspace/ui/persian/persian-number"
import { Price } from "@workspace/ui/persian/price"
import { TomanGlyph } from "@workspace/ui/persian/toman-glyph"

import type {
  ActivityCategory,
  ActivityPoint,
  CatalogSection,
  DashboardActivity,
  DashboardOverview,
} from "@/lib/api"
import { buildPrintDocument } from "@/lib/print-pdf"

const MAX_TOP_BRANDS = 10
const MAX_BAR_LABEL_POINTS = 14

const PRINT_CSS = `
@page { size: A4 portrait; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: #fff; color: #000; }
body {
  font-family: var(--font-sans), Tahoma, sans-serif;
  font-size: 9.5pt;
  line-height: 1.7;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
  font-variant-numeric: tabular-nums;
}
.toman-glyph { font-family: var(--font-toman, var(--font-sans, Tahoma)), sans-serif; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
.report { width: 100%; margin: 0 auto; }
@media screen {
  body { background: #ececec; padding: 20px 0; }
  .report { width: 210mm; padding: 12mm; background: #fff; min-height: 297mm; box-shadow: 0 2px 16px rgba(0,0,0,0.18); }
}
@media print {
  html, body { width: 100%; max-width: 100%; }
  .report { width: 100%; max-width: 100%; margin: 0; padding: 12mm 12mm 14mm; }
}
.report-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 6mm 8mm;
  padding-bottom: 5mm;
  margin-bottom: 2mm;
  border-bottom: 2px solid #000;
}
.brand-title { margin: 0; font-size: 18pt; font-weight: 800; line-height: 1.3; }
.brand-sub { margin: 1.5mm 0 0; font-size: 9pt; color: #333; }
.report-head > div { min-width: 0; }
.head-meta { display: flex; flex-direction: column; gap: 1mm; font-size: 8pt; color: #333; text-align: end; }
.head-meta strong { color: #000; font-weight: 700; }
.section { margin-top: 7mm; }
.section.status-page { break-before: page; }
.section-title {
  display: flex;
  align-items: center;
  gap: 2mm;
  margin: 0 0 3.5mm;
  padding-bottom: 1.5mm;
  border-bottom: 1px solid #000;
  font-size: 12pt;
  font-weight: 800;
  break-after: avoid;
}
.section-title::before { content: ""; display: inline-block; width: 3mm; height: 3mm; background: #000; }
.sub-title { margin: 5mm 0 2mm; font-size: 10pt; font-weight: 700; break-after: avoid; }
.kpis { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 3mm; }
.kpis.four { grid-template-columns: repeat(4, minmax(0, 1fr)); }
.kpi { min-width: 0; border: 1px solid #9b9b9b; border-radius: 2.5mm; padding: 3mm 3.5mm; background: #fff; break-inside: avoid; }
.kpi.shaded { background: #f3f3f3; }
.kpi-label { margin: 0 0 1mm; font-size: 8pt; color: #333; }
.kpi-value { margin: 0; font-size: 13.5pt; font-weight: 800; line-height: 1.4; overflow-wrap: anywhere; }
.kpi-hint { margin: 0.5mm 0 0; font-size: 7.5pt; color: #4d4d4d; }
.panel { margin-top: 3.5mm; padding: 4mm; border: 1px solid #b5b5b5; border-radius: 2.5mm; break-inside: avoid; }
.panel-title { margin: 0 0 2mm; font-size: 10pt; font-weight: 700; }
.panel-note { margin: 1.5mm 0 0; font-size: 7.5pt; color: #4d4d4d; }
.legend { display: flex; align-items: center; gap: 6mm; margin: 0 0 1.5mm; font-size: 8pt; color: #333; }
.legend-item { display: inline-flex; align-items: center; gap: 1.5mm; }
.legend-swatch { display: inline-block; width: 4.5mm; height: 2.5mm; border-radius: 0.6mm; }
.legend-swatch.sale { background: #000; }
.legend-swatch.purchase { background: #9a9a9a; }
.legend-unit { margin-inline-start: auto; color: #444; }
.chart-svg { display: block; width: 100%; height: auto; }
.daily-title { margin: 3mm 0 1.5mm; font-size: 8.5pt; font-weight: 700; }
.empty-box { padding: 9mm 3mm; border: 1px solid #c9c9c9; border-radius: 2.5mm; background: #f7f7f7; text-align: center; font-size: 8.5pt; color: #444; }
.notice { margin-top: 3mm; padding: 2.5mm 3mm; border: 1px dashed #777; border-radius: 2.5mm; background: #f3f3f3; font-size: 8pt; color: #333; }
table { width: 100%; max-width: 100%; table-layout: fixed; border-collapse: collapse; font-size: 8.5pt; }
thead { display: table-header-group; }
th { padding: 1.7mm 2mm; border: 1px solid #b5b5b5; background: #e6e6e6; font-weight: 700; text-align: start; }
td { padding: 1.6mm 2mm; border: 1px solid #c9c9c9; vertical-align: middle; overflow-wrap: anywhere; }
tr { break-inside: avoid; }
tr.total td { background: #f3f3f3; font-weight: 700; }
.num { text-align: center; }
.cat-share { display: flex; align-items: center; gap: 2mm; min-width: 26mm; }
.cat-track { display: flex; flex: 1; height: 2mm; border-radius: 1mm; background: #e6e6e6; overflow: hidden; }
.cat-bar { height: 100%; border-radius: 1mm; background: #2f2f2f; }
.report-footer { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 2mm 4mm; margin-top: 6mm; padding-top: 2mm; border-top: 1px solid #999; font-size: 7.5pt; color: #444; break-inside: avoid; }
`

function isoDayToJalali(iso: string): JalaliParts {
  return toJalaliPartsUtc(new Date(`${iso.slice(0, 10)}T00:00:00Z`))
}

function shortJalali(iso: string): string {
  const parts = isoDayToJalali(iso)
  return `${formatPersianNumber(parts.month)}${DATE_SEP}${formatPersianNumber(parts.day)}`
}

function fullJalali(iso: string): string {
  return formatJalaliParts(isoDayToJalali(iso))
}

interface ChartUnit {
  scale: number
  prefix: string
}

function chartUnit(maxValue: number): ChartUnit {
  if (maxValue >= 1_000_000_000) {
    return { scale: 1_000_000_000, prefix: "میلیارد " }
  }
  if (maxValue >= 1_000_000) {
    return { scale: 1_000_000, prefix: "میلیون " }
  }
  if (maxValue >= 1_000) {
    return { scale: 1_000, prefix: "هزار " }
  }
  return { scale: 1, prefix: "" }
}

/** Axis tick in the chart's unit, at most one decimal for small values. */
function formatAxisValue(value: number, scale: number): string {
  const scaled = value / scale
  if (scaled >= 10) return formatPersianNumber(Math.round(scaled))
  return formatPersianNumber(Math.round(scaled * 10) / 10)
}

/** Compact bar label — whole units once the number reaches two digits. */
function formatBarValue(value: number, scale: number): string {
  const scaled = value / scale
  if (scaled >= 10) return formatPersianNumber(Math.round(scaled))
  return formatPersianNumber(Math.round(scaled * 10) / 10)
}

function TrendChart({ series }: { series: ActivityPoint[] }) {
  if (!series.some((point) => point.sale > 0 || point.purchase > 0)) {
    return (
      <div className="empty-box">برای این بازه خرید یا فروشی ثبت نشده است.</div>
    )
  }
  const width = 720
  const height = 240
  const plotLeft = 58
  const plotRight = 714
  const plotTop = 26
  const plotBottom = 198
  const plotWidth = plotRight - plotLeft
  const plotHeight = plotBottom - plotTop
  const maxValue = Math.max(
    1,
    ...series.flatMap((point) => [point.sale, point.purchase])
  )
  const unit = chartUnit(maxValue)
  const groupWidth = plotWidth / Math.max(series.length, 1)
  const barWidth = Math.min(groupWidth * 0.34, 18)
  const barGap = Math.min(3, groupWidth * 0.08)
  const tickStep = series.length > 7 ? Math.ceil(series.length / 6) : 1
  const showBarLabels = series.length <= MAX_BAR_LABEL_POINTS
  const gridValues = [0, maxValue / 2, maxValue]

  return (
    <>
      <div className="legend">
        <span className="legend-item">
          <span className="legend-swatch sale" />
          فروش
        </span>
        <span className="legend-item">
          <span className="legend-swatch purchase" />
          خرید
        </span>
        <span className="legend-unit">
          واحد: {unit.prefix}
          <TomanGlyph />
        </span>
      </div>
      <svg
        className="chart-svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="نمودار روند خرید و فروش"
        style={{ direction: "ltr" }}
      >
        {gridValues.map((value) => {
          const y = plotBottom - (value / maxValue) * plotHeight
          return (
            <g key={value}>
              <line
                x1={plotLeft}
                x2={plotRight}
                y1={y}
                y2={y}
                stroke={value === 0 ? "#555" : "#c9c9c9"}
                strokeWidth={value === 0 ? 1.2 : 0.8}
                strokeDasharray={value === 0 ? undefined : "3 3"}
              />
              <text
                x={plotLeft - 7}
                y={y + 3.5}
                textAnchor="end"
                fontSize={10}
                fill="#333"
              >
                {formatAxisValue(value, unit.scale)}
              </text>
            </g>
          )
        })}
        {series.map((point, index) => {
          // Chronological direction (oldest on the left, newest on the right),
          // matching the on-screen dashboard chart.
          const center = plotLeft + (index + 0.5) * groupWidth
          const saleHeight = (point.sale / maxValue) * plotHeight
          const purchaseHeight = (point.purchase / maxValue) * plotHeight
          const saleX = center - barGap / 2 - barWidth
          const purchaseX = center + barGap / 2
          const saleTop = plotBottom - saleHeight
          const purchaseTop = plotBottom - purchaseHeight
          const showTick = index % tickStep === 0 || index === series.length - 1
          return (
            <g key={point.date}>
              {point.sale > 0 ? (
                <>
                  <rect
                    x={saleX}
                    y={saleTop}
                    width={barWidth}
                    height={saleHeight}
                    fill="#000"
                  />
                  {showBarLabels ? (
                    <text
                      x={saleX + barWidth / 2}
                      y={Math.max(saleTop - 4, 11)}
                      textAnchor="middle"
                      fontSize={9.5}
                      fontWeight={600}
                      fill="#000"
                    >
                      {formatBarValue(point.sale, unit.scale)}
                    </text>
                  ) : null}
                </>
              ) : null}
              {point.purchase > 0 ? (
                <>
                  <rect
                    x={purchaseX}
                    y={purchaseTop}
                    width={barWidth}
                    height={purchaseHeight}
                    fill="#9a9a9a"
                  />
                  {showBarLabels ? (
                    <text
                      x={purchaseX + barWidth / 2}
                      y={Math.max(purchaseTop - 4, 11)}
                      textAnchor="middle"
                      fontSize={9.5}
                      fontWeight={600}
                      fill="#333"
                    >
                      {formatBarValue(point.purchase, unit.scale)}
                    </text>
                  ) : null}
                </>
              ) : null}
              {showTick ? (
                <text
                  x={center}
                  y={plotBottom + 17}
                  textAnchor="middle"
                  fontSize={10}
                  fill="#333"
                >
                  {shortJalali(point.date)}
                </text>
              ) : null}
            </g>
          )
        })}
      </svg>
      {!showBarLabels ? (
        <>
          <h4 className="daily-title">مقادیر روزانه</h4>
          <table>
            <colgroup>
              <col style={{ width: "24%" }} />
              <col style={{ width: "38%" }} />
              <col style={{ width: "38%" }} />
            </colgroup>
            <thead>
              <tr>
                <th>تاریخ</th>
                <th className="num">فروش</th>
                <th className="num">خرید</th>
              </tr>
            </thead>
            <tbody>
              {series.map((point) => (
                <tr key={point.date}>
                  <td>{shortJalali(point.date)}</td>
                  <td className="num">
                    <Price value={point.sale} />
                  </td>
                  <td className="num">
                    <Price value={point.purchase} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : null}
    </>
  )
}

function CategoryTable({ categories }: { categories: ActivityCategory[] }) {
  if (categories.length === 0) {
    return (
      <div className="empty-box">
        در این بازه فروشی برای تفکیک دسته‌بندی ثبت نشده است.
      </div>
    )
  }
  const maxPercent = Math.max(1, ...categories.map((item) => item.percent))
  return (
    <table>
      <colgroup>
        <col style={{ width: "22%" }} />
        <col style={{ width: "30%" }} />
        <col style={{ width: "12%" }} />
        <col style={{ width: "36%" }} />
      </colgroup>
      <thead>
        <tr>
          <th>بخش</th>
          <th className="num">مبلغ فروش</th>
          <th className="num">سهم</th>
          <th>نمودار سهم</th>
        </tr>
      </thead>
      <tbody>
        {categories.map((category) => (
          <tr key={category.top_group}>
            <td>{category.top_group}</td>
            <td className="num">
              <Price value={category.amount} />
            </td>
            <td className="num">
              <PersianNumber value={category.percent} />٪
            </td>
            <td>
              <span className="cat-share">
                <span className="cat-track">
                  <span
                    className="cat-bar"
                    style={{
                      display: "block",
                      width: `${Math.max((category.percent / maxPercent) * 100, 1)}%`,
                    }}
                  />
                </span>
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

interface TopBrand {
  brand: string
  count: number
  stockValue: number
}

function topBrandsOf(sections: CatalogSection[]): TopBrand[] {
  const totals = new Map<string, TopBrand>()
  for (const section of sections) {
    for (const entry of section.brands) {
      const current = totals.get(entry.brand) ?? {
        brand: entry.brand,
        count: 0,
        stockValue: 0,
      }
      current.count += entry.count
      current.stockValue += entry.stock_value
      totals.set(entry.brand, current)
    }
  }
  return Array.from(totals.values())
    .sort((a, b) => b.count - a.count || b.stockValue - a.stockValue)
    .slice(0, MAX_TOP_BRANDS)
}

export interface DashboardPdfData {
  periodLabel: string
  overview: DashboardOverview
  activity: DashboardActivity
  breakdown: CatalogSection[]
  threshold: number
}

export function DashboardPdfReport({
  periodLabel,
  overview,
  activity,
  breakdown,
  threshold,
}: DashboardPdfData) {
  const preparedAt = formatPersianDateTime(new Date())
  const visibleSections = breakdown.filter(
    (section) => section.items > 0 || section.top_group !== "سایر"
  )
  const totals = visibleSections.reduce(
    (acc, section) => ({
      items: acc.items + section.items,
      brands: acc.brands + section.brand_count,
      stockValue: acc.stockValue + section.stock_value,
    }),
    { items: 0, brands: 0, stockValue: 0 }
  )
  const topBrands = topBrandsOf(visibleSections)
  const dateRange =
    activity.from_date && activity.to_date
      ? `${fullJalali(activity.from_date)} تا ${fullJalali(activity.to_date)}`
      : null

  return (
    <>
      <style dangerouslySetInnerHTML={{ __html: PRINT_CSS }} />
      <article className="report">
        <header className="report-head">
          <div>
            <h1 className="brand-title">گزارش داشبورد چهارسوق</h1>
            <p className="brand-sub">خرید و فروش و وضعیت کالا</p>
          </div>
          <div className="head-meta">
            <span>
              بازه گزارش: <strong>{periodLabel}</strong>
            </span>
            {dateRange ? <span>از {dateRange}</span> : null}
            <span>تاریخ تهیه: {preparedAt}</span>
          </div>
        </header>

        <section className="section">
          <h2 className="section-title">خرید و فروش</h2>
          <div className="kpis">
            <div className="kpi shaded">
              <p className="kpi-label">فروش کل</p>
              <p className="kpi-value">
                <Price value={activity.sale_total} />
              </p>
              <p className="kpi-hint">در {periodLabel}</p>
            </div>
            <div className="kpi shaded">
              <p className="kpi-label">خرید کل</p>
              <p className="kpi-value">
                <Price value={activity.purchase_total} />
              </p>
              <p className="kpi-hint">در {periodLabel}</p>
            </div>
            <div className="kpi">
              <p className="kpi-label">ارزش موجودی</p>
              <p className="kpi-value">
                <Price value={overview.stock_value} />
              </p>
              <p className="kpi-hint">مجموع قیمت × موجودی</p>
            </div>
          </div>

          {activity.configured === false ? (
            <p className="notice">
              اتصال پارسینا برای نمایش فروش و خرید تنظیم نشده است.
            </p>
          ) : null}

          <div className="panel">
            <h3 className="panel-title">روند خرید و فروش</h3>
            <TrendChart series={activity.series} />
          </div>

          <div className="panel">
            <h3 className="panel-title">ترکیب فروش دسته‌بندی‌ها</h3>
            <CategoryTable categories={activity.categories} />
            {activity.categories_partial ? (
              <p className="panel-note">
                سهم بخش‌ها بر اساس بخشی از فاکتورهای بازه محاسبه شده است.
              </p>
            ) : null}
          </div>
        </section>

        <section className="section status-page">
          <h2 className="section-title">وضعیت کالا</h2>
          <div className="kpis four">
            <div className="kpi">
              <p className="kpi-label">کل کالا‌ها</p>
              <p className="kpi-value">
                <PersianNumber value={overview.total} />
              </p>
              <p className="kpi-hint">قلم کالای فعال</p>
            </div>
            <div className="kpi">
              <p className="kpi-label">موجودی کم</p>
              <p className="kpi-value">
                <PersianNumber value={overview.low} />
              </p>
              <p className="kpi-hint">
                آستانه: <PersianNumber value={threshold} /> قلم
              </p>
            </div>
            <div className="kpi">
              <p className="kpi-label">ناموجود</p>
              <p className="kpi-value">
                <PersianNumber value={overview.out} />
              </p>
              <p className="kpi-hint">موجودی صفر</p>
            </div>
            <div className="kpi">
              <p className="kpi-label">اختلاف قیمت رقبا</p>
              <p className="kpi-value">
                <PersianNumber value={overview.price_alerts} />
              </p>
              <p className="kpi-hint">
                کالا · اختلاف بیش از{" "}
                <PersianNumber value={overview.price_alert_percent} />٪ با قیمت
                رقیب
              </p>
            </div>
          </div>

          {visibleSections.length > 0 ? (
            <>
              <h3 className="sub-title">آمار بخش‌ها</h3>
              <table>
                <colgroup>
                  <col style={{ width: "28%" }} />
                  <col style={{ width: "22%" }} />
                  <col style={{ width: "20%" }} />
                  <col style={{ width: "30%" }} />
                </colgroup>
                <thead>
                  <tr>
                    <th>بخش</th>
                    <th className="num">تعداد اقلام</th>
                    <th className="num">برندها</th>
                    <th className="num">ارزش موجودی</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleSections.map((section) => (
                    <tr key={section.top_group}>
                      <td>{section.top_group}</td>
                      <td className="num">
                        <PersianNumber value={section.items} />
                      </td>
                      <td className="num">
                        <PersianNumber value={section.brand_count} />
                      </td>
                      <td className="num">
                        <Price value={section.stock_value} />
                      </td>
                    </tr>
                  ))}
                  <tr className="total">
                    <td>جمع کل</td>
                    <td className="num">
                      <PersianNumber value={totals.items} />
                    </td>
                    <td className="num">
                      <PersianNumber value={totals.brands} />
                    </td>
                    <td className="num">
                      <Price value={totals.stockValue} />
                    </td>
                  </tr>
                </tbody>
              </table>
            </>
          ) : null}

          {topBrands.length > 0 ? (
            <>
              <h3 className="sub-title">برندهای برتر</h3>
              <table>
                <colgroup>
                  <col style={{ width: "42%" }} />
                  <col style={{ width: "24%" }} />
                  <col style={{ width: "34%" }} />
                </colgroup>
                <thead>
                  <tr>
                    <th>برند</th>
                    <th className="num">تعداد اقلام</th>
                    <th className="num">ارزش موجودی</th>
                  </tr>
                </thead>
                <tbody>
                  {topBrands.map((brand) => (
                    <tr key={brand.brand}>
                      <td>{brand.brand}</td>
                      <td className="num">
                        <PersianNumber value={brand.count} />
                      </td>
                      <td className="num">
                        <Price value={brand.stockValue} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : null}
        </section>

        <footer className="report-footer">
          <span>چهارسوق — گزارش داشبورد</span>
          <span>این گزارش به‌صورت خودکار از داشبورد چهارسوق تهیه شده است.</span>
        </footer>
      </article>
    </>
  )
}

/** Renders the dashboard report as a standalone A4 print/PDF document. */
export async function buildDashboardPdfHtml(
  data: DashboardPdfData
): Promise<string> {
  const body = renderToStaticMarkup(<DashboardPdfReport {...data} />)
  return buildPrintDocument({
    title: `گزارش داشبورد چهارسوق — ${data.periodLabel}`,
    body,
    extraCss: "",
  })
}
