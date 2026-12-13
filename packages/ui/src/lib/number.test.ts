import { describe, expect, it } from "vitest"

import { DECIMAL_SEP, THOUSAND_SEP } from "./locale"
import { formatPersianPercent, isZeroPercent } from "./number"

describe("formatPersianPercent", () => {
  it("uses Persian digits, one decimal by default, and U+066A", () => {
    expect(formatPersianPercent(12.5)).toBe(`۱۲${DECIMAL_SEP}۵٪`)
    expect(formatPersianPercent(0.4)).toBe(`۰${DECIMAL_SEP}۴٪`)
    expect(formatPersianPercent(1000)).toBe(`۱${THOUSAND_SEP}۰۰۰٪`)
  })

  it("drops a trailing zero and never leaves a bare decimal mark", () => {
    expect(formatPersianPercent(12)).toBe("۱۲٪")
    expect(formatPersianPercent(-3.25)).toBe(`۳${DECIMAL_SEP}۳٪`)
  })

  it("supports whole percents and signed output", () => {
    expect(formatPersianPercent(12.5, { digits: 0 })).toBe("۱۳٪")
    expect(formatPersianPercent(0.4, { digits: 0 })).toBe("۰٪")
    expect(formatPersianPercent(3.2, { signed: true })).toBe(
      `+۳${DECIMAL_SEP}۲٪`
    )
    expect(formatPersianPercent(-3.2, { signed: true })).toBe(
      `−۳${DECIMAL_SEP}۲٪`
    )
    expect(formatPersianPercent(0, { signed: true })).toBe("۰٪")
  })

  it("marks non-finite values as unknown", () => {
    expect(formatPersianPercent(Number.NaN)).toBe("—")
    expect(formatPersianPercent(Number.POSITIVE_INFINITY)).toBe("—")
  })
})

describe("isZeroPercent", () => {
  it("matches the displayed precision", () => {
    expect(isZeroPercent(0.04)).toBe(true)
    expect(isZeroPercent(-0.04)).toBe(true)
    expect(isZeroPercent(0.05)).toBe(false)
    expect(isZeroPercent(0.4, 0)).toBe(true)
  })
})
