"use client"

import { useEffect, useState } from "react"

import { SettingsLoadError } from "./settings-load-error"

import { BusyLabel } from "@workspace/ui/primitives/busy-label"
import { Button } from "@workspace/ui/primitives/button"
import { Input } from "@workspace/ui/primitives/input"
import { toast } from "@workspace/ui/primitives/sonner"
import {
  formatPersianNumber,
  parsePriceFilterInput,
} from "@workspace/ui/lib/number"

import { api } from "@/lib/api"

/** Dashboard cutoff for "our price vs the linked competitor price" alerts. */
export function CompetitorPriceAlertSettings() {
  const [value, setValue] = useState("")
  const [loaded, setLoaded] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [reloadToken, setReloadToken] = useState(0)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoadError(null)
    api
      .settings()
      .then((data) => {
        if (!cancelled) {
          setValue(String(data.competitor_price_alert_percent))
          setLoaded(true)
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLoadError(err instanceof Error ? err.message : "خطایی رخ داد.")
        }
      })
    return () => {
      cancelled = true
    }
  }, [reloadToken])

  async function save() {
    const raw = value.trim()
    if (raw === "") {
      toast.error("درصد اختلاف قیمت را وارد کنید.")
      return
    }
    const percent = Number(raw)
    if (!Number.isInteger(percent) || percent < 0 || percent > 1000) {
      toast.error("درصد باید عدد صحیح بین ۰ تا ۱۰۰۰ باشد.")
      return
    }
    setBusy(true)
    try {
      const data = await api.updateSettings({
        competitor_price_alert_percent: percent,
      })
      setValue(String(data.competitor_price_alert_percent))
      toast.success("آستانه اختلاف قیمت رقبا ذخیره شد.")
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : "خطایی رخ داد.")
    } finally {
      setBusy(false)
    }
  }

  if (loadError) {
    return (
      <SettingsLoadError
        message={loadError}
        onRetry={() => {
          setLoadError(null)
          setReloadToken((token) => token + 1)
        }}
      />
    )
  }

  if (!loaded) {
    return (
      <div
        className="h-10 animate-pulse rounded-2xl bg-muted"
        aria-label="در حال بارگذاری"
      />
    )
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <Input
          value={value === "" ? "" : formatPersianNumber(value)}
          onChange={(e) => setValue(parsePriceFilterInput(e.target.value))}
          placeholder="مثلاً ۱۰"
          aria-label="آستانه اختلاف قیمت رقبا (درصد)"
          inputMode="numeric"
          maxLength={4}
          className="h-11 sm:h-8"
        />
        <span className="text-sm text-muted-foreground">٪</span>
        <Button
          onClick={save}
          disabled={busy || value.trim() === ""}
          aria-busy={busy}
          className="h-11 shrink-0 sm:h-8"
        >
          <BusyLabel
            busy={busy}
            idle="ذخیره"
            busyLabel={<span className="sr-only">در حال ذخیره…</span>}
            spinner
          />
        </Button>
      </div>
      <p className="text-xs leading-6 text-muted-foreground">
        کالا‌هایی که در حالت «قیمت رقیب» هستند و قیمتشان با قیمت رقیب بیش از این
        درصد اختلاف دارد (کمتر یا بیشتر) در داشبورد هشدار داده می‌شوند.
      </p>
    </div>
  )
}
