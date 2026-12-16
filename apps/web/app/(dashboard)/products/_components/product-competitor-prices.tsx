"use client"

import { useCallback, useEffect, useState } from "react"
import { ExternalLink, LoaderCircle, Plus, Trash2 } from "lucide-react"

import { Badge } from "@workspace/ui/primitives/badge"
import { BusyLabel } from "@workspace/ui/primitives/busy-label"
import { BusyRefreshIcon } from "@workspace/ui/primitives/busy-refresh-icon"
import { Button } from "@workspace/ui/primitives/button"
import { Input } from "@workspace/ui/primitives/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/primitives/select"
import { Skeleton } from "@workspace/ui/primitives/skeleton"
import { toast } from "@workspace/ui/primitives/sonner"
import { Price } from "@workspace/ui/persian/price"
import { PersianDateTime } from "@workspace/ui/persian/persian-date"
import { formatPersianPercent } from "@workspace/ui/lib/number"
import { toTomanAmount } from "@/lib/money"
import {
  ApiRequestError,
  api,
  type CompetitorListing,
  type CompetitorStore,
} from "@/lib/api"

/** Stores that publish a recorded price (as opposed to an "effective" price). */
const TRACKING_STORES: ReadonlySet<CompetitorStore> = new Set([
  "sofa",
  "digifresh",
])

const STORE_LABELS: Record<CompetitorStore, string> = {
  digikala: "دیجی‌کالا",
  technolife: "تکنولایف",
  sofa: "سوفا",
  digifresh: "دیجی‌فرش",
  other: "سایر فروشگاه‌ها",
}

const STORE_URL_PLACEHOLDERS: Record<CompetitorStore, string> = {
  digikala: "مثلاً https://www.digikala.com/product/…",
  technolife: "مثلاً https://www.technolife.ir/product/…",
  sofa: "مثلاً https://sofamobl.com/product/…",
  digifresh: "مثلاً https://digifarsh.com/product/…",
  other: "مثلاً https://example.com/product/…",
}

function isUrlMatchingStore(url: string, store: CompetitorStore): boolean {
  const raw = url.trim()
  if (!raw) return true
  try {
    const hostname = new URL(raw).hostname.toLowerCase().replace(/\.$/, "")
    if (store === "digikala")
      return hostname === "digikala.com" || hostname === "www.digikala.com"
    if (store === "technolife")
      return (
        hostname === "technolife.ir" ||
        hostname === "www.technolife.ir" ||
        hostname === "technolife.com" ||
        hostname === "www.technolife.com"
      )
    if (store === "sofa")
      return hostname === "sofamobl.com" || hostname === "www.sofamobl.com"
    if (store === "digifresh")
      return hostname === "digifarsh.com" || hostname === "www.digifarsh.com"
    return true
  } catch {
    return true
  }
}

function listingStoreLabel(listing: CompetitorListing): string {
  if (listing.store !== "other") return STORE_LABELS[listing.store]
  try {
    return new URL(listing.url).hostname
  } catch {
    return STORE_LABELS.other
  }
}

const STATUS_LABELS: Record<CompetitorListing["status"], string> = {
  pending: "در انتظار بررسی",
  success: "دریافت شد",
  not_found: "صفحه پیدا نشد",
  unavailable: "استخراج در دسترس نیست",
  blocked: "دسترسی محدود شد",
  failed: "دریافت ناموفق",
  manual: "ثبت دستی",
}

function statusBadgeVariant(
  status: CompetitorListing["status"]
): "default" | "secondary" | "destructive" | "warning" | "outline" {
  switch (status) {
    case "success":
      return "default"
    case "manual":
      return "secondary"
    case "pending":
      return "outline"
    case "blocked":
    case "failed":
      return "destructive"
    default:
      return "warning"
  }
}

function toPersianError(error: unknown): string {
  if (error instanceof ApiRequestError) return error.message
  return "عملیات انجام نشد. دوباره تلاش کنید."
}

function FilledSlotCard({
  listing,
  busy,
  canEdit,
  onLinkUpdate,
  onCheck,
  onSizeChange,
  onDelete,
}: {
  listing: CompetitorListing
  busy: boolean
  canEdit: boolean
  onLinkUpdate: (url: string) => void
  onCheck: (url: string) => void
  onSizeChange: (label: string) => void
  onDelete: () => void
}) {
  const [url, setUrl] = useState(listing.url)
  const [confirmDelete, setConfirmDelete] = useState(false)

  useEffect(() => {
    setUrl(listing.url)
    setConfirmDelete(false)
  }, [listing])

  const trimmedUrl = url.trim()
  const urlMismatch =
    trimmedUrl !== "" && !isUrlMatchingStore(trimmedUrl, listing.store)
  const linkDirty = trimmedUrl !== listing.url.trim()
  const canPersist = !busy && !urlMismatch && trimmedUrl !== "" && linkDirty

  function persistLink() {
    const trimmed = url.trim()
    if (!trimmed) return
    if (!isUrlMatchingStore(trimmed, listing.store)) return
    if (trimmed === listing.url.trim()) return
    onLinkUpdate(trimmed)
  }

  function handleUrlBlur() {
    // Only normalise whitespace here; persisting is explicit via the save
    // button so a stray blur cannot PATCH the link by accident.
    setUrl((current) => current.trim())
  }

  return (
    <article className="space-y-2 rounded-2xl border border-border bg-background p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="secondary">{listingStoreLabel(listing)}</Badge>
          <Badge variant={statusBadgeVariant(listing.status)}>
            {STATUS_LABELS[listing.status]}
          </Badge>
          {busy ? (
            <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
              <LoaderCircle
                className="size-3.5 animate-spin"
                aria-hidden="true"
              />
              در حال ذخیره…
            </span>
          ) : linkDirty && canPersist ? (
            <span className="text-[11px] text-muted-foreground">
              تغییر ذخیره نشده؛ دکمه «ذخیره لینک» را بزنید
            </span>
          ) : null}
        </div>
        <a
          href={listing.url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex h-11 shrink-0 items-center gap-1.5 rounded-xl border border-border bg-background px-3 text-xs font-medium text-foreground shadow-xs transition-[color,background-color,border-color] hover:bg-muted active:scale-[0.98] sm:h-8"
        >
          مشاهده در فروشگاه
          <ExternalLink
            className="size-3.5 shrink-0 text-muted-foreground"
            aria-hidden="true"
          />
        </a>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 rounded-2xl bg-muted/50 px-3 py-1.5">
        <div>
          <p className="text-xs text-muted-foreground">
            {TRACKING_STORES.has(listing.store) ? "قیمت ثبت‌شده" : "قیمت مؤثر"}
          </p>
          {listing.effective_price !== null ? (
            <p className="text-base font-semibold">
              <Price
                value={
                  toTomanAmount(
                    listing.effective_price,
                    listing.effective_currency
                  ) ?? listing.effective_price
                }
              />
              {!listing.price_is_fresh ? (
                <span className="ms-2 text-[11px] font-normal text-muted-foreground">
                  (قدیمی)
                </span>
              ) : null}
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">
              قیمت تازه دریافت نشده
            </p>
          )}
        </div>
        <div>
          <p className="text-xs text-muted-foreground">تغییر قیمت روزانه</p>
          {listing.price_change_percent !== null ? (
            <p
              className={`text-sm font-semibold ${
                listing.price_change_percent > 0
                  ? "text-destructive"
                  : listing.price_change_percent < 0
                    ? "text-success"
                    : "text-muted-foreground"
              }`}
            >
              {formatPersianPercent(listing.price_change_percent, {
                signed: true,
              })}
              {listing.previous_price !== null &&
              listing.previous_observed_at !== null ? (
                <span className="ms-2 text-[11px] font-normal text-muted-foreground">
                  قبلی:{" "}
                  <Price
                    value={
                      toTomanAmount(
                        listing.previous_price,
                        listing.previous_currency
                      ) ?? listing.previous_price
                    }
                  />{" "}
                  · <PersianDateTime value={listing.previous_observed_at} />
                </span>
              ) : null}
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">داده دو روز لازم است</p>
          )}
        </div>
        <div>
          <p className="text-xs text-muted-foreground">موجودی</p>
          <p className="text-sm font-medium">
            {listing.effective_in_stock === null
              ? "نامشخص"
              : listing.effective_in_stock
                ? "موجود"
                : "ناموجود"}
          </p>
        </div>
      </div>

      {listing.store === "digifresh" ? (
        canEdit && listing.size_options.length > 0 ? (
          <div className="space-y-1.5">
            <p className="text-xs font-medium text-muted-foreground">
              سایز فرش
            </p>
            <Select
              value={listing.size_label}
              onValueChange={(value) => {
                if (
                  typeof value === "string" &&
                  value !== "" &&
                  value !== listing.size_label
                ) {
                  onSizeChange(value)
                }
              }}
              disabled={busy}
            >
              <SelectTrigger
                className="w-full sm:w-64"
                aria-label="انتخاب سایز فرش"
              >
                <SelectValue>
                  {(value: string | null) => value || "انتخاب سایز"}
                </SelectValue>
              </SelectTrigger>
              <SelectContent align="start">
                {listing.size_options.map((option) => (
                  <SelectItem key={option.label} value={option.label}>
                    <span className="min-w-0 flex-1 truncate">
                      {option.label}
                    </span>
                    <Price value={option.price} />
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : listing.size_label ? (
          <p className="text-xs text-muted-foreground">
            سایز فرش:{" "}
            <span className="font-medium text-foreground">
              {listing.size_label}
            </span>
          </p>
        ) : canEdit ? (
          <p className="text-[11px] leading-4 text-muted-foreground">
            سایزهای صفحه پس از یک بررسی موفق لینک نمایش داده می‌شوند.
          </p>
        ) : null
      ) : null}

      {!canEdit && listing.last_checked_at ? (
        <p className="text-[11px] text-muted-foreground">
          آخرین بررسی: <PersianDateTime value={listing.last_checked_at} />
        </p>
      ) : null}

      {listing.last_error ? (
        <p role="alert" className="text-xs text-destructive">
          {listing.last_error}
        </p>
      ) : null}

      {canEdit ? (
        <div className="space-y-1.5">
          <p className="text-xs font-medium text-muted-foreground">
            لینک صفحه محصول
          </p>
          <div className="min-w-0 space-y-1">
            <Input
              type="url"
              value={url}
              onChange={(event) => setUrl(event.target.value)}
              onBlur={handleUrlBlur}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault()
                  if (canPersist) persistLink()
                  ;(event.target as HTMLInputElement).blur()
                }
              }}
              placeholder={STORE_URL_PLACEHOLDERS[listing.store]}
              aria-label={`لینک صفحه محصول ${listingStoreLabel(listing)}`}
              aria-invalid={urlMismatch || undefined}
              title={trimmedUrl || undefined}
              dir="ltr"
              autoComplete="off"
              autoCorrect="off"
              autoCapitalize="off"
              spellCheck={false}
              inputMode="url"
              className="h-9 w-full min-w-0 text-left text-sm text-ellipsis placeholder:font-normal placeholder:text-muted-foreground/70"
              required
              disabled={busy}
            />
            {urlMismatch ? (
              <p
                role="alert"
                className="text-[11px] leading-4 text-destructive"
              >
                دامنه لینک با فروشگاه انتخاب‌شده هم‌خوانی ندارد.
              </p>
            ) : null}
          </div>
        </div>
      ) : (
        <p
          className="truncate text-xs text-muted-foreground"
          dir="ltr"
          title={listing.url}
        >
          {listing.url}
        </p>
      )}

      {canEdit ? (
        <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
          <Button
            size="sm"
            variant="outline"
            disabled={!canPersist}
            onClick={persistLink}
            className="h-11 rounded-2xl sm:h-8"
          >
            ذخیره لینک
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={busy || trimmedUrl === "" || urlMismatch}
            onClick={() => onCheck(url.trim())}
            className="h-11 rounded-2xl sm:h-8"
          >
            <BusyRefreshIcon busy={busy} />
            بررسی لینک
          </Button>
          <span className="hidden text-[11px] leading-4 text-muted-foreground sm:inline">
            آخرین بررسی:{" "}
            {listing.last_checked_at ? (
              <PersianDateTime value={listing.last_checked_at} />
            ) : (
              "هنوز بررسی نشده"
            )}
          </span>
          <span className="col-span-2 flex gap-1 sm:col-span-1 sm:ms-auto">
            {confirmDelete ? (
              <>
                <Button
                  size="sm"
                  variant="destructive"
                  disabled={busy}
                  onClick={onDelete}
                  className="h-11 flex-1 rounded-2xl sm:h-8 sm:flex-none"
                >
                  <Trash2 /> تأیید حذف
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy}
                  onClick={() => setConfirmDelete(false)}
                  className="h-11 rounded-2xl sm:h-8"
                >
                  انصراف
                </Button>
              </>
            ) : (
              <Button
                size="sm"
                variant="destructive"
                disabled={busy}
                onClick={() => setConfirmDelete(true)}
                className="h-11 w-full rounded-2xl sm:h-8 sm:w-auto"
              >
                <Trash2 /> حذف
              </Button>
            )}
          </span>
        </div>
      ) : null}
    </article>
  )
}

function EmptySlotCard({
  store,
  busy,
  onCreate,
}: {
  store: CompetitorStore
  busy: boolean
  onCreate: (url: string) => void
}) {
  const [url, setUrl] = useState("")
  const trimmedUrl = url.trim()
  const urlMismatch =
    trimmedUrl !== "" && !isUrlMatchingStore(trimmedUrl, store)

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const trimmed = url.trim()
    if (!trimmed || urlMismatch) return
    onCreate(trimmed)
  }

  return (
    <article className="space-y-3 rounded-2xl border border-dashed border-border bg-background p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="secondary">{STORE_LABELS[store]}</Badge>
          <span className="text-[11px] text-muted-foreground">
            لینکی ثبت نشده است
          </span>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="space-y-2">
        <p className="text-xs font-medium text-muted-foreground">
          لینک صفحه محصول {STORE_LABELS[store]} را وارد کنید
        </p>
        <div className="min-w-0 space-y-1">
          <Input
            type="url"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            onBlur={(event) => setUrl(event.target.value.trim())}
            placeholder={STORE_URL_PLACEHOLDERS[store]}
            aria-label={`لینک صفحه محصول ${STORE_LABELS[store]}`}
            aria-invalid={urlMismatch || undefined}
            title={trimmedUrl || undefined}
            dir="ltr"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="off"
            spellCheck={false}
            inputMode="url"
            className="h-9 w-full min-w-0 text-left text-sm text-ellipsis placeholder:font-normal placeholder:text-muted-foreground/70"
            required
            disabled={busy}
          />
          {urlMismatch ? (
            <p role="alert" className="text-[11px] leading-4 text-destructive">
              دامنه لینک با فروشگاه انتخاب‌شده هم‌خوانی ندارد.
            </p>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="submit"
            size="sm"
            disabled={busy || trimmedUrl === "" || urlMismatch}
            aria-busy={busy}
            className="h-11 w-full rounded-2xl sm:h-8 sm:w-auto"
          >
            <BusyLabel
              busy={busy}
              idle={
                <span className="inline-flex items-center gap-1">
                  <Plus className="size-4" aria-hidden="true" />
                  ثبت لینک
                </span>
              }
              busyLabel="ثبت لینک"
              spinner
            />
          </Button>
          {busy ? (
            <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
              <LoaderCircle
                className="size-3.5 animate-spin"
                aria-hidden="true"
              />
              در حال ذخیره…
            </span>
          ) : null}
        </div>
      </form>
    </article>
  )
}

export function ProductCompetitorPrices({
  productId,
  stores,
  onChanged,
  onListingsChanged,
  canEdit = true,
}: {
  productId: number
  /** Link slots for the product's catalog section (identical in both modes). */
  stores: readonly CompetitorStore[]
  onChanged?: () => void
  /** Latest listings, so the parent can recompute the suggested price. */
  onListingsChanged?: (listings: CompetitorListing[]) => void
  /** `false` renders the stored prices without any edit controls. */
  canEdit?: boolean
}) {
  const trackingOnly = stores.some((store) => TRACKING_STORES.has(store))
  const [listings, setListings] = useState<CompetitorListing[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [busyKey, setBusyKey] = useState<number | string | null>(null)
  const [checkAllBusy, setCheckAllBusy] = useState(false)

  const refresh = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      setListings(await api.competitorListings(productId))
    } catch (err) {
      setLoadError(toPersianError(err))
    } finally {
      setLoading(false)
    }
  }, [productId])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    // A failed read must not overwrite the parent's server-provided prices
    // with an empty list.
    if (!loading && loadError === null) onListingsChanged?.(listings)
  }, [listings, loading, loadError, onListingsChanged])

  async function mutate(
    id: number,
    action: () => Promise<CompetitorListing>,
    successMessage = "لینک رقیب به‌روزرسانی شد."
  ): Promise<boolean> {
    setBusyKey(id)
    try {
      const updated = await action()
      setListings((current) =>
        current.map((listing) => (listing.id === id ? updated : listing))
      )
      onChanged?.()
      toast.success(successMessage)
      return true
    } catch (err) {
      toast.error(toPersianError(err))
      return false
    } finally {
      setBusyKey(null)
    }
  }

  async function createListing(store: CompetitorStore, url: string) {
    const trimmed = url.trim()
    if (!trimmed) return
    setBusyKey(`create-${store}`)
    try {
      const created = await api.createCompetitorListing(
        productId,
        store,
        trimmed
      )
      setListings((current) => [...current, created])
      onChanged?.()
      toast.success("لینک رقیب اضافه شد.")
      // بررسی خودکار دفعه اول در پس‌زمینه: خطای آن داخل کارت (last_error)
      // می‌نشیند و پیام سراسری موفقیت ساخت را خراب نمی‌کند.
      try {
        setBusyKey(created.id)
        const checked = await api.checkCompetitorListing(created.id)
        setListings((current) =>
          current.map((listing) =>
            listing.id === created.id ? checked : listing
          )
        )
        onChanged?.()
      } catch {
        // Refresh so the card shows the fetch status/last_error instead.
        try {
          setListings(await api.competitorListings(productId))
        } catch {
          // Keep the created listing visible; the card will retry on demand.
        }
      } finally {
        setBusyKey(null)
      }
    } catch (err) {
      toast.error(toPersianError(err))
      setBusyKey(null)
    }
  }

  async function removeListing(id: number) {
    setBusyKey(id)
    try {
      await api.deleteCompetitorListing(id)
      setListings((current) => current.filter((listing) => listing.id !== id))
      onChanged?.()
      toast.success("لینک رقیب حذف شد.")
    } catch (err) {
      toast.error(toPersianError(err))
    } finally {
      setBusyKey(null)
    }
  }

  async function checkAllListings() {
    if (checkAllBusy || busyKey !== null) return
    setCheckAllBusy(true)
    try {
      setListings(await api.checkAllCompetitorListings(productId))
      onChanged?.()
      toast.success("قیمت تمام رقبا به‌روزرسانی شد.")
    } catch (err) {
      toast.error(toPersianError(err))
    } finally {
      setCheckAllBusy(false)
    }
  }

  const anyBusy = busyKey !== null || checkAllBusy

  const byStore = new Map(listings.map((listing) => [listing.store, listing]))

  return (
    <section className="space-y-2.5 rounded-2xl border border-border bg-muted/30 p-2.5 text-start">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold">
            {trackingOnly ? "تغییرات قیمت روزانه" : "قیمت فروشگاه‌های دیگر"}
          </h3>
          <p className="mt-1 text-xs leading-5 text-muted-foreground">
            {trackingOnly
              ? canEdit
                ? "لینک محصول را وارد کنید تا قیمت و تغییر روزانه آن ثبت شود."
                : "قیمت و تغییر روزانه ثبت‌شده را می‌بینید."
              : canEdit
                ? "لینک هر فروشگاه را وارد کنید تا قیمت به‌صورت خودکار بررسی شود."
                : "قیمت‌ها و وضعیت ثبت‌شده فروشگاه‌ها را می‌بینید."}
          </p>
        </div>
        {canEdit ? (
          <Button
            size="sm"
            variant="outline"
            disabled={loading || anyBusy || listings.length === 0}
            onClick={() => void checkAllListings()}
            aria-busy={checkAllBusy}
            className="h-11 w-full justify-center gap-2 rounded-2xl sm:h-9 sm:w-auto sm:min-w-48"
          >
            <BusyRefreshIcon busy={checkAllBusy} />
            به‌روزرسانی همه قیمت‌ها
          </Button>
        ) : null}
      </div>

      {loadError && listings.length > 0 ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
        >
          <span>{loadError}</span>
          <Button
            size="sm"
            variant="outline"
            disabled={loading}
            onClick={() => void refresh()}
            className="h-9 sm:h-8"
          >
            تلاش مجدد
          </Button>
        </div>
      ) : null}

      {loadError && listings.length === 0 && !loading ? (
        <div
          role="alert"
          className="flex flex-col items-start gap-3 rounded-2xl border border-destructive/30 bg-destructive/5 p-4 sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="space-y-1">
            <p className="text-sm font-medium">دریافت لینک‌های رقبا ممکن نشد.</p>
            <p className="text-sm text-muted-foreground">{loadError}</p>
          </div>
          <Button
            size="sm"
            variant="outline"
            onClick={() => void refresh()}
            className="h-9 sm:h-8"
          >
            تلاش مجدد
          </Button>
        </div>
      ) : null}

      {loading ? (
        <div
          className="grid gap-3 sm:grid-cols-2"
          role="status"
          aria-label="در حال بارگذاری منابع قیمت"
        >
          <span className="sr-only">در حال بارگذاری منابع قیمت…</span>
          {stores.map((store) => (
            <div
              key={store}
              aria-hidden="true"
              className="space-y-2 rounded-2xl border border-border bg-background p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <Skeleton className="h-5 w-16" />
                  <Skeleton className="h-5 w-20" />
                </div>
                <Skeleton className="h-8 w-32" />
              </div>
              <Skeleton className="h-14 w-full rounded-2xl" />
              <div className="space-y-1.5">
                <Skeleton className="h-3 w-28" />
                <Skeleton className="h-9 w-full" />
              </div>
              <div className="flex gap-2">
                <Skeleton className="h-8 w-24" />
                <Skeleton className="h-8 w-24" />
              </div>
            </div>
          ))}
        </div>
      ) : loadError && listings.length === 0 ? null : (
        <div className="grid gap-3 sm:grid-cols-2">
          {stores.map((store) => {
            const listing = byStore.get(store)
            if (!listing) {
              return canEdit ? (
                <EmptySlotCard
                  key={store}
                  store={store}
                  busy={busyKey === `create-${store}` || checkAllBusy}
                  onCreate={(url) => void createListing(store, url)}
                />
              ) : (
                <article
                  key={store}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-dashed border-border bg-background p-3 sm:p-4"
                >
                  <Badge variant="secondary">{STORE_LABELS[store]}</Badge>
                  <span className="text-[11px] text-muted-foreground">
                    لینکی ثبت نشده است
                  </span>
                </article>
              )
            }
            return (
              <FilledSlotCard
                key={listing.id}
                listing={listing}
                busy={busyKey === listing.id || checkAllBusy}
                canEdit={canEdit}
                onLinkUpdate={(url) =>
                  void mutate(listing.id, async () => {
                    // Saving a replacement link immediately checks it too, so
                    // the new price arrives in one click.
                    await api.updateCompetitorListing(listing.id, {
                      store: listing.store,
                      url,
                      is_active: true,
                    })
                    return api.checkCompetitorListing(listing.id)
                  })
                }
                onCheck={(url) =>
                  void mutate(listing.id, async () => {
                    if (url !== listing.url.trim()) {
                      await api.updateCompetitorListing(listing.id, {
                        store: listing.store,
                        url,
                        is_active: true,
                      })
                    }
                    return api.checkCompetitorListing(listing.id)
                  })
                }
                onSizeChange={(label) =>
                  void mutate(
                    listing.id,
                    async () => {
                      await api.updateCompetitorListing(listing.id, {
                        size_label: label,
                      })
                      return api.checkCompetitorListing(listing.id)
                    },
                    "سایز فرش ذخیره شد."
                  )
                }
                onDelete={() => void removeListing(listing.id)}
              />
            )
          })}
        </div>
      )}
    </section>
  )
}
