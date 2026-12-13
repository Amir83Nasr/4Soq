import { DATE_SEP, DECIMAL_SEP, FA_DIGITS, THOUSAND_SEP } from "./locale"

const LATIN_DIGIT_RE = /[0-9]/g

export function toPersianDigits(value: string | number | bigint): string {
  return String(value).replace(LATIN_DIGIT_RE, (d) => FA_DIGITS[Number(d)] ?? d)
}

/** Persian/Arabic digits in, Latin digits out. Backend/API use only. */
export function toLatinDigits(value: string | number | bigint): string {
  return String(value)
    .replace(/[۰-۹]/g, (d) => String("۰۱۲۳۴۵۶۷۸۹".indexOf(d)))
    .replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x0660))
}

/** Price filter keystroke in (fa/ar/en digits, `٬` separators), Latin digit string out. */
export function parsePriceFilterInput(value: string): string {
  return toLatinDigits(value).replace(/[^0-9]/g, "")
}

function groupThousands(digits: string): string {
  const clean = digits.replace(/[^0-9]/g, "") || "0"
  return clean.replace(/\B(?=(\d{3})+(?!\d))/g, THOUSAND_SEP)
}

/** Machine value in, Persian display string out. Never persist the result. */
export function formatPersianNumber(value: number | string | bigint): string {
  const raw = String(value).trim()
  const sign = raw.startsWith("-") ? "-" : ""
  const unsigned = sign ? raw.slice(1) : raw
  const [int = "", frac] = unsigned.split(".")
  const grouped = groupThousands(int)
  const ascii =
    frac !== undefined ? `${grouped}.${frac.replace(/[^0-9]/g, "")}` : grouped
  // Decimal mark is DECIMAL_SEP here; DATE_SEP stays reserved for Jalali dates.
  return toPersianDigits(`${sign}${ascii}`).replace(".", DECIMAL_SEP)
}

/** U+066A ARABIC PERCENT SIGN — the only percent mark the UI renders. */
const PERCENT_SIGN = "٪"

export type PercentDigits = 0 | 1

export interface PercentFormatOptions {
  /** Fraction digits: `0` for whole percents (default `1`). */
  digits?: PercentDigits
  /** Prefix `+` for gains and `−` (U+2212) for losses. */
  signed?: boolean
}

function roundPercentMagnitude(value: number, digits: PercentDigits): number {
  const factor = digits === 0 ? 1 : 10
  return Math.round(Math.abs(value) * factor) / factor
}

/**
 * Machine percent in, Persian display out — one rounding rule for every
 * table cell, card, and dialog. The magnitude is rounded half away from zero
 * like the backend's money rounding; a signed zero never prints a sign.
 */
export function formatPersianPercent(
  value: number,
  options: PercentFormatOptions = {}
): string {
  if (!Number.isFinite(value)) return "—"
  const digits = options.digits ?? 1
  const magnitude = roundPercentMagnitude(value, digits)
  const text =
    digits === 0 ? String(magnitude) : magnitude.toFixed(1).replace(/\.0$/, "")
  const sign = options.signed && magnitude > 0 ? (value > 0 ? "+" : "−") : ""
  return `${sign}${formatPersianNumber(text)}${PERCENT_SIGN}`
}

/** True when `value` is zero at the displayed precision. */
export function isZeroPercent(
  value: number,
  digits: PercentDigits = 1
): boolean {
  return roundPercentMagnitude(value, digits) === 0
}

export { DATE_SEP }
