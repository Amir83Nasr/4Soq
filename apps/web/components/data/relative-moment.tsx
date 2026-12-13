"use client"

import { PersianDateTime } from "@workspace/ui/persian/persian-date"
import { formatPersianDateTime } from "@workspace/ui/lib/date"
import { formatPersianRelativeTime } from "@workspace/ui/lib/relative-time"

/** Relative moment with the exact time as a hover tooltip. */
export function RelativeMoment({ value, now }: { value: string; now: number }) {
  const relative = formatPersianRelativeTime(value, now)
  if (relative === null) return <PersianDateTime value={value} />
  return <span title={formatPersianDateTime(value)}>{relative}</span>
}
