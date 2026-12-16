"use client"

import { useMemo } from "react"
import { Bar, BarChart, CartesianGrid, XAxis } from "recharts"

import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@workspace/ui/primitives/card"
import { ChartContainer, ChartTooltip } from "@workspace/ui/primitives/chart"
import { toPersianDigits } from "@workspace/ui/lib/number"
import { PersianNumber } from "@workspace/ui/persian/persian-number"
import { Price } from "@workspace/ui/persian/price"

import type { ReportBreakdownRow, ReportKind } from "@/lib/api"

// Every model gets its own series, in the shared chart palette (--chart-1..10).
const CHART_COLOR_COUNT = 10

type ModelSeries = {
  key: string
  label: string
  color: string
  total: number
  percent: number
}

type CategoryTotal = {
  category: string
  total: number
  percent: number
}

type ChartPoint = { category: string } & Record<string, string | number>

function buildChart(rows: ReportBreakdownRow[]) {
  const positive = rows.filter((row) => row.amount > 0)
  if (positive.length === 0) return null

  const modelTotals = new Map<string, number>()
  for (const row of positive) {
    modelTotals.set(row.model, (modelTotals.get(row.model) ?? 0) + row.amount)
  }
  const orderedModels = [...modelTotals.entries()].sort(
    ([nameA, totalA], [nameB, totalB]) =>
      totalB - totalA || nameA.localeCompare(nameB, "fa")
  )

  const seriesKeys = new Map<string, string>()
  orderedModels.forEach(([model], index) => {
    seriesKeys.set(model, `model${index}`)
  })

  const categoryTotals = new Map<string, number>()
  const cells = new Map<string, Map<string, number>>()
  for (const row of positive) {
    const key = seriesKeys.get(row.model)
    if (!key) continue
    categoryTotals.set(
      row.category,
      (categoryTotals.get(row.category) ?? 0) + row.amount
    )
    const byCategory = cells.get(row.category) ?? new Map<string, number>()
    byCategory.set(key, (byCategory.get(key) ?? 0) + row.amount)
    cells.set(row.category, byCategory)
  }

  const grandTotal = [...categoryTotals.values()].reduce(
    (sum, value) => sum + value,
    0
  )
  if (grandTotal <= 0) return null

  const series: ModelSeries[] = orderedModels.map(([model, total], index) => ({
    key: `model${index}`,
    label: toPersianDigits(model),
    color: `var(--chart-${(index % CHART_COLOR_COUNT) + 1})`,
    total,
    percent: Math.round((total / grandTotal) * 1000) / 10,
  }))

  const orderedCategories = [...categoryTotals.entries()].sort(
    ([nameA, totalA], [nameB, totalB]) =>
      totalB - totalA || nameA.localeCompare(nameB, "fa")
  )
  const categories: CategoryTotal[] = orderedCategories.map(
    ([category, total]) => ({
      category,
      total,
      percent: Math.round((total / grandTotal) * 1000) / 10,
    })
  )
  const data: ChartPoint[] = orderedCategories.map(([category]) => {
    const point: ChartPoint = { category }
    const byCategory = cells.get(category)
    for (const item of series) {
      point[item.key] = byCategory?.get(item.key) ?? 0
    }
    return point
  })

  return { data, series, categories }
}

/** Stacked amount split per catalog category and sale/purchase model. */
export function ReportBreakdownChart({
  kind,
  rows,
}: {
  kind: ReportKind
  rows: ReportBreakdownRow[]
}) {
  const noun = kind === "sale" ? "فروش" : "خرید"
  const chart = useMemo(() => buildChart(rows), [rows])

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          نمودار {noun} بر اساس دسته‌بندی کالا و مدل {noun}
        </CardTitle>
        <p className="text-xs leading-5 text-muted-foreground">
          ارتفاع هر ستون ترکیب مدل‌های {noun} در همان دسته‌بندی را نشان می‌دهد؛
          مبلغ کل هر دسته‌بندی در پایین آمده است.
        </p>
      </CardHeader>
      <CardContent>
        {chart === null ? (
          <p className="rounded-2xl border border-border/70 bg-muted/30 px-3 py-10 text-center text-xs text-muted-foreground">
            در این بازه {noun}ی برای تفکیک دسته‌بندی و مدل {noun} ثبت نشده است.
          </p>
        ) : (
          <div className="flex flex-col gap-4">
            <ChartContainer
              config={Object.fromEntries(
                chart.series.map((item) => [
                  item.key,
                  { label: item.label, color: item.color },
                ])
              )}
              dir="rtl"
              className="aspect-auto h-64 w-full sm:h-72"
            >
              <BarChart
                accessibilityLayer
                data={chart.data}
                margin={{ top: 12, right: 8, left: 8, bottom: 0 }}
                barCategoryGap="30%"
                stackOffset="expand"
              >
                <CartesianGrid vertical={false} />
                <XAxis
                  dataKey="category"
                  tickLine={false}
                  axisLine={false}
                  tickMargin={8}
                  fontSize={10}
                  interval={0}
                  reversed
                />
                <ChartTooltip
                  cursor={false}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null
                    const point = payload[0]?.payload as ChartPoint | undefined
                    if (!point) return null
                    return (
                      <div className="rounded-lg border border-border/50 bg-background px-2.5 py-2 text-xs shadow-xl">
                        <p className="font-medium">{point.category}</p>
                        <ul className="mt-1.5 flex flex-col gap-1">
                          {chart.series
                            .filter((item) => Number(point[item.key] ?? 0) > 0)
                            .map((item) => (
                              <li
                                key={item.key}
                                className="flex items-center gap-2"
                              >
                                <span
                                  aria-hidden="true"
                                  className="size-2 shrink-0 rounded-xs"
                                  style={{ backgroundColor: item.color }}
                                />
                                <span className="text-muted-foreground">
                                  {item.label}
                                </span>
                                <span className="ms-auto ps-3 font-medium tabular-nums">
                                  <Price value={Number(point[item.key] ?? 0)} />
                                </span>
                              </li>
                            ))}
                        </ul>
                      </div>
                    )
                  }}
                />
                {chart.series.map((item, index) => (
                  <Bar
                    key={item.key}
                    dataKey={item.key}
                    stackId="total"
                    fill={`var(--color-${item.key})`}
                    stroke="var(--card)"
                    strokeWidth={2}
                    radius={
                      index === chart.series.length - 1 ? [4, 4, 0, 0] : 0
                    }
                  />
                ))}
              </BarChart>
            </ChartContainer>
            <div className="flex flex-col gap-2">
              <h3 className="text-xs font-medium text-muted-foreground">
                سهم دسته‌بندی‌ها
              </h3>
              <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {chart.categories.map((item) => (
                  <li
                    key={item.category}
                    className="flex flex-col gap-0.5 rounded-xl border border-border/60 bg-muted/30 px-2.5 py-1.5 text-xs"
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="font-medium">{item.category}</span>
                      <span className="shrink-0 text-muted-foreground">
                        <PersianNumber value={item.percent} />٪
                      </span>
                    </span>
                    <Price value={item.total} className="font-medium" />
                  </li>
                ))}
              </ul>
            </div>
            <div className="flex flex-col gap-2">
              <h3 className="text-xs font-medium text-muted-foreground">
                سهم مدل‌های {noun}
              </h3>
              <ul className="grid gap-2 sm:grid-cols-2">
                {chart.series.map((item) => (
                  <li
                    key={item.key}
                    className="flex items-center gap-2 rounded-xl border border-border/60 bg-muted/30 px-2.5 py-1.5 text-xs"
                  >
                    <span
                      aria-hidden="true"
                      className="size-2 shrink-0 rounded-xs"
                      style={{ backgroundColor: item.color }}
                    />
                    <span className="min-w-0 flex-1 truncate font-medium">
                      {item.label}
                    </span>
                    <span className="shrink-0 text-muted-foreground">
                      <PersianNumber value={item.percent} />٪
                    </span>
                    <Price
                      value={item.total}
                      className="shrink-0 font-medium"
                    />
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
