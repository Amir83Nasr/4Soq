"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import { CalendarDaysIcon } from "lucide-react"

import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/primitives/select"
import { Button } from "@workspace/ui/primitives/button"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@workspace/ui/primitives/popover"
import { Separator } from "@workspace/ui/primitives/separator"
import { JalaliRangeCalendar } from "@workspace/ui/persian/persian-calendar"
import {
  compareJalaliParts,
  formatJalaliParts,
  jalaliDaySpan,
  jalaliPartsToIsoDay,
  toJalaliParts,
  toJalaliPartsUtc,
  type JalaliParts,
} from "@workspace/ui/lib/jalali"

import type { CardexPeriod, CardexPeriodKey } from "@/lib/api"

export type CustomRange = { from: string; to: string }

export const FALLBACK_PERIODS: CardexPeriod[] = [
  { key: "today", label: "امروز", from_date: "", to_date: "" },
  { key: "3_days", label: "۳ روز گذشته", from_date: "", to_date: "" },
  { key: "7_days", label: "۷ روز گذشته", from_date: "", to_date: "" },
  { key: "30_days", label: "۳۰ روز گذشته", from_date: "", to_date: "" },
]

/** Mirrors the API cap for a manual window. */
const MAX_CUSTOM_RANGE_DAYS = 90
const CUSTOM_RANGE_LIMIT_HINT = "بازه دلخواه حداکثر ۹۰ روز است."
const CUSTOM_RANGE_TOO_LONG = "بازه انتخابی بیش از ۹۰ روز است."

function isoDayToJalali(iso: string): JalaliParts {
  return toJalaliPartsUtc(new Date(`${iso}T00:00:00Z`))
}

interface PeriodRangePickerProps {
  /** Periods returned by the report, or the shared fallback list. */
  periods: CardexPeriod[]
  period: CardexPeriodKey
  onPeriodChange: (period: CardexPeriodKey) => void
  customRange: CustomRange | null
  onCustomRangeChange: (range: CustomRange | null) => void
  /** Report window used to seed the calendar when no custom range exists. */
  fallbackFrom: string | null
  fallbackTo: string | null
  /** Period restored when the picker closes without applying a range. */
  defaultPeriod: CardexPeriodKey
  ariaLabel: string
  triggerClassName: string
}

/**
 * Period tabs + custom Jalali range picker, shared by the cardex and report
 * views. The parent owns the applied period/range (it drives the fetch); this
 * component owns the transient picker state.
 */
export function PeriodRangePicker({
  periods,
  period,
  onPeriodChange,
  customRange,
  onCustomRangeChange,
  fallbackFrom,
  fallbackTo,
  defaultPeriod,
  ariaLabel,
  triggerClassName,
}: PeriodRangePickerProps) {
  const [pickerOpen, setPickerOpen] = useState(false)
  const [draftFrom, setDraftFrom] = useState<JalaliParts | null>(null)
  const [draftTo, setDraftTo] = useState<JalaliParts | null>(null)
  const [rangeError, setRangeError] = useState<string | null>(null)
  const previousPeriod = useRef<CardexPeriodKey>(defaultPeriod)
  const pickerAnchor = useRef<HTMLDivElement | null>(null)
  const today = useMemo(() => toJalaliParts(new Date()), [])

  // Keep the "restore on dismiss" target in sync with external period changes
  // (e.g. clearing the report filters resets the period from the parent).
  useEffect(() => {
    if (period !== "custom") previousPeriod.current = period
  }, [period])

  function periodLabel(value: CardexPeriodKey | null): string {
    if (value === "custom") {
      return customRange
        ? `${formatJalaliParts(isoDayToJalali(customRange.from))} تا ${formatJalaliParts(isoDayToJalali(customRange.to))}`
        : "بازه دلخواه"
    }
    return (
      periods.find((item) => item.key === value)?.label ??
      periods.find((item) => item.key === defaultPeriod)?.label ??
      "بازه زمانی"
    )
  }

  function openCustomPicker() {
    setRangeError(null)
    setPickerOpen(true)
    if (customRange !== null) {
      setDraftFrom(isoDayToJalali(customRange.from))
      setDraftTo(isoDayToJalali(customRange.to))
      return
    }
    if (fallbackFrom !== null && fallbackTo !== null) {
      setDraftFrom(isoDayToJalali(fallbackFrom))
      setDraftTo(isoDayToJalali(fallbackTo))
      return
    }
    setDraftFrom(null)
    setDraftTo(null)
  }

  function handlePeriodChange(value: CardexPeriodKey) {
    if (value === "custom") {
      if (period !== "custom") previousPeriod.current = period
      onPeriodChange("custom")
      openCustomPicker()
      return
    }
    setPickerOpen(false)
    onPeriodChange(value)
  }

  function handlePickerOpenChange(open: boolean) {
    setPickerOpen(open)
    // Dismissing the picker without applying a range must not leave the tab
    // stuck on an empty "custom" window.
    if (!open && period === "custom" && customRange === null) {
      onPeriodChange(previousPeriod.current)
    }
  }

  function handleSelectDay(day: JalaliParts) {
    setRangeError(null)
    if (draftFrom === null || draftTo !== null) {
      setDraftFrom(day)
      setDraftTo(null)
      return
    }
    if (compareJalaliParts(day, draftFrom) < 0) {
      setDraftTo(draftFrom)
      setDraftFrom(day)
      return
    }
    setDraftTo(day)
  }

  function applyCustomRange() {
    if (draftFrom === null || draftTo === null) return
    if (jalaliDaySpan(draftFrom, draftTo) > MAX_CUSTOM_RANGE_DAYS) {
      setRangeError(CUSTOM_RANGE_TOO_LONG)
      return
    }
    onCustomRangeChange({
      from: jalaliPartsToIsoDay(draftFrom),
      to: jalaliPartsToIsoDay(draftTo),
    })
    setPickerOpen(false)
  }

  return (
    <div
      ref={pickerAnchor}
      className="flex w-full items-center gap-1 sm:w-auto"
    >
      <Popover open={pickerOpen} onOpenChange={handlePickerOpenChange}>
        <Select
          value={period}
          onValueChange={(value) =>
            handlePeriodChange(value as CardexPeriodKey)
          }
        >
          <SelectTrigger className={triggerClassName} aria-label={ariaLabel}>
            <SelectValue>
              {(value: string | null) =>
                periodLabel(value as CardexPeriodKey | null)
              }
            </SelectValue>
          </SelectTrigger>
          <SelectContent align="start">
            <SelectGroup>
              <SelectLabel>بازه گزارش</SelectLabel>
              {periods.map((item) => (
                <SelectItem key={item.key} value={item.key}>
                  {item.label}
                </SelectItem>
              ))}
            </SelectGroup>
            <SelectSeparator />
            <SelectGroup>
              <SelectItem value="custom">بازه دلخواه…</SelectItem>
            </SelectGroup>
          </SelectContent>
        </Select>
        {period === "custom" ? (
          <PopoverTrigger
            render={
              <Button
                type="button"
                variant="outline"
                size="icon-sm"
                aria-label="تغییر بازه دلخواه"
                className="max-md:size-11"
              />
            }
          >
            <CalendarDaysIcon />
          </PopoverTrigger>
        ) : null}
        <PopoverContent
          anchor={pickerAnchor}
          align="start"
          className="w-78 p-3"
        >
          <JalaliRangeCalendar
            from={draftFrom}
            to={draftTo}
            maxDate={today}
            onSelect={handleSelectDay}
          />
          <Separator className="my-3" />
          <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span>از: {draftFrom ? formatJalaliParts(draftFrom) : "—"}</span>
            <span>تا: {draftTo ? formatJalaliParts(draftTo) : "—"}</span>
          </div>
          <p className="mt-2 text-[11px] leading-4 text-muted-foreground">
            {CUSTOM_RANGE_LIMIT_HINT}
          </p>
          {rangeError ? (
            <p role="alert" className="mt-2 text-[11px] text-destructive">
              {rangeError}
            </p>
          ) : null}
          <div className="mt-3 flex items-center gap-2">
            <Button
              type="button"
              size="sm"
              className="flex-1"
              disabled={draftFrom === null || draftTo === null}
              onClick={applyCustomRange}
            >
              اعمال بازه
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => setPickerOpen(false)}
            >
              بستن
            </Button>
          </div>
        </PopoverContent>
      </Popover>
    </div>
  )
}
