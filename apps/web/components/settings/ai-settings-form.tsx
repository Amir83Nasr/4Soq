"use client"

import { useEffect, useState } from "react"

import { SettingsLoadError } from "./settings-load-error"
import { ChevronDown, FlaskConical } from "lucide-react"

import { BusyLabel } from "@workspace/ui/primitives/busy-label"
import { Button } from "@workspace/ui/primitives/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@workspace/ui/primitives/collapsible"
import { Input } from "@workspace/ui/primitives/input"
import { Spinner } from "@workspace/ui/primitives/spinner"
import { toast } from "@workspace/ui/primitives/sonner"
import { Textarea } from "@workspace/ui/primitives/textarea"

import { api, type AISettings } from "@/lib/api"

const TEST_PROMPT = "سلام! در یک جمله کوتاه بگو آماده‌ای."

/** AI connection and per-analysis additional-instructions editor for management accounts. */
export function AISettingsForm() {
  const [baseUrl, setBaseUrl] = useState("")
  const [apiKey, setApiKey] = useState("")
  const [modelId, setModelId] = useState("")
  const [productPrompt, setProductPrompt] = useState("")
  const [dashboardPrompt, setDashboardPrompt] = useState("")
  const [reportPrompt, setReportPrompt] = useState("")
  const [purchaseReportPrompt, setPurchaseReportPrompt] = useState("")
  const [assistantPrompt, setAssistantPrompt] = useState("")
  const [apiKeySet, setApiKeySet] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [reloadToken, setReloadToken] = useState(0)
  const [busy, setBusy] = useState(false)
  const [testing, setTesting] = useState(false)

  function apply(data: AISettings) {
    setBaseUrl(data.base_url ?? "")
    setModelId(data.model_id ?? "")
    setProductPrompt(data.product_system_prompt ?? "")
    setDashboardPrompt(data.dashboard_system_prompt ?? "")
    setReportPrompt(data.report_system_prompt ?? "")
    setPurchaseReportPrompt(data.purchase_report_system_prompt ?? "")
    setAssistantPrompt(data.assistant_system_prompt ?? "")
    setApiKeySet(data.api_key_set)
    setApiKey("")
  }

  useEffect(() => {
    let cancelled = false
    setLoadError(null)
    api
      .aiSettings()
      .then((data) => {
        if (!cancelled) {
          apply(data)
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
    setBusy(true)
    try {
      const data = await api.updateAISettings({
        base_url: baseUrl.trim(),
        api_key: apiKey === "" ? null : apiKey,
        model_id: modelId.trim(),
        product_system_prompt: productPrompt,
        dashboard_system_prompt: dashboardPrompt,
        report_system_prompt: reportPrompt,
        purchase_report_system_prompt: purchaseReportPrompt,
        assistant_system_prompt: assistantPrompt,
      })
      apply(data)
      toast.success("تنظیمات هوش مصنوعی ذخیره شد.")
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : "خطایی رخ داد.")
    } finally {
      setBusy(false)
    }
  }

  async function testConnection() {
    if (testing) return
    setTesting(true)
    try {
      await api.testAIConnection(TEST_PROMPT)
      toast.success("اتصال هوش مصنوعی درست کار می‌کند.")
    } catch (err: unknown) {
      toast.error(
        err instanceof Error ? err.message : "آزمایش اتصال انجام نشد."
      )
    } finally {
      setTesting(false)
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
        className="h-48 animate-pulse rounded-2xl bg-muted"
        aria-label="در حال بارگذاری"
      />
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm leading-6 text-muted-foreground">
        آدرس پایه باید به یک سرویس سازگار با OpenAI اشاره کند و مسیر تکمیل گفتگو
        به{" "}
        <span dir="ltr" className="font-mono text-xs">
          POST /chat/completions
        </span>{" "}
        اضافه می‌شود.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1.5 sm:col-span-2">
          <span className="text-sm font-medium">آدرس پایه (Base URL)</span>
          <Input
            dir="ltr"
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            placeholder="https://api.gapgpt.ir/v1"
            aria-label="آدرس پایه هوش مصنوعی"
            className="h-11 sm:h-9"
          />
          <span className="text-xs text-muted-foreground">
            خالی گذاشتن این فیلد، مقدار پیش‌فرض را برمی‌گرداند.
          </span>
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">شناسه مدل (Model ID)</span>
          <Input
            dir="ltr"
            value={modelId}
            onChange={(e) => setModelId(e.target.value)}
            placeholder="gapgpt-deepseek-v4.1-flash"
            aria-label="شناسه مدل هوش مصنوعی"
            className="h-11 sm:h-9"
          />
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">کلید API</span>
          <Input
            dir="ltr"
            type="password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            autoComplete="new-password"
            placeholder={
              apiKeySet ? "ذخیره شده است (برای تغییر وارد کنید)" : "sk-..."
            }
            aria-label="کلید API هوش مصنوعی"
            className="h-11 sm:h-9"
          />
        </label>
      </div>
      <div className="flex flex-col gap-2 border-t border-border/70 pt-4">
        <h2 className="text-sm font-semibold">دستورهای تکمیلی هوش مصنوعی</h2>
        <p className="text-xs leading-6 text-muted-foreground">
          هر بخش یک دستور سیستمی پایه دارد که همیشه به مدل فرستاده می‌شود. متن
          این فیلدها به انتهای همان دستور پایه اضافه می‌شود و جایگزین آن نمی‌شود؛
          خالی گذاشتن هر فیلد یعنی هیچ دستور تکمیلی برای آن بخش فرستاده نمی‌شود.
        </p>
      </div>
      <div className="grid gap-3">
        <PromptCard
          title="دستورهای تکمیلی تحلیل کالا"
          hint="اختیاری؛ به دستور پایه تحلیل کالا اضافه می‌شود: فروش، موجودی، خرید، قیمت و رقبا."
          value={productPrompt}
          onChange={setProductPrompt}
        />
        <PromptCard
          title="دستورهای تکمیلی تحلیل داشبورد"
          hint="اختیاری؛ به دستور پایه تحلیل داشبورد اضافه می‌شود: فروش، خرید، جریان نقدی، موجودی و بازار در بازه انتخابی."
          value={dashboardPrompt}
          onChange={setDashboardPrompt}
        />
        <PromptCard
          title="دستورهای تکمیلی تحلیل گزارش فروش"
          hint="اختیاری؛ به دستور پایه تحلیل گزارش فروش اضافه می‌شود: شاخص‌ها، پرفروش‌ها، افت فروش، دسته‌بندی‌ها، موجودی و پیشنهادهای عملیاتی."
          value={reportPrompt}
          onChange={setReportPrompt}
        />
        <PromptCard
          title="دستورهای تکمیلی تحلیل گزارش خرید"
          hint="اختیاری؛ به دستور پایه تحلیل گزارش خرید اضافه می‌شود: پیشنهاد خرید فوری و برنامه‌ریزی‌شده و پیشنهاد افزایش فروش کالاهای دارای موجودی مازاد."
          value={purchaseReportPrompt}
          onChange={setPurchaseReportPrompt}
        />
        <PromptCard
          title="دستورهای تکمیلی دستیار هوشمند"
          hint="اختیاری؛ به دستور پایه دستیار هوشمند اضافه می‌شود؛ داده‌های زنده پنل همیشه به‌صورت خودکار توسط سرور اضافه می‌شوند."
          value={assistantPrompt}
          onChange={setAssistantPrompt}
        />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button
          onClick={save}
          disabled={busy || testing}
          aria-busy={busy}
          className="h-11 shrink-0 sm:h-9"
        >
          <BusyLabel
            busy={busy}
            idle="ذخیره تنظیمات"
            busyLabel={<span className="sr-only">در حال ذخیره…</span>}
            spinner
          />
        </Button>
        <Button
          type="button"
          onClick={testConnection}
          disabled={busy || testing}
          aria-busy={testing}
          variant="outline"
          className="h-11 shrink-0 gap-2 sm:h-9"
        >
          {testing ? (
            <Spinner active />
          ) : (
            <FlaskConical className="size-4" aria-hidden="true" />
          )}
          <span>آزمایش اتصال</span>
        </Button>
      </div>
    </div>
  )
}

/** Collapsible prompt editor card — starts closed to keep the settings page compact. */
function PromptCard({
  title,
  hint,
  value,
  onChange,
}: {
  title: string
  hint: string
  value: string
  onChange: (value: string) => void
}) {
  return (
    <Collapsible
      defaultOpen={false}
      className="group/collapsible overflow-hidden rounded-2xl border bg-card"
    >
      <CollapsibleTrigger className="flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-3 text-start transition-colors hover:bg-muted/40 focus-visible:outline-1 focus-visible:outline-ring data-panel-open:border-b md:px-4">
        <div className="flex min-w-0 items-center gap-2">
          <ChevronDown
            className="size-4 shrink-0 text-muted-foreground transition-transform duration-200 group-data-panel-open/collapsible:rotate-180"
            aria-hidden="true"
          />
          <span className="text-sm font-medium">{title}</span>
        </div>
      </CollapsibleTrigger>
      <CollapsibleContent className="transition-[height] duration-200 ease-out data-ending-style:h-0 data-starting-style:h-0 data-open:h-(--collapsible-panel-height)">
        <label className="flex flex-col gap-1.5 p-3 md:p-4">
          <Textarea
            dir="rtl"
            rows={8}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            aria-label={title}
            className="min-h-44 text-xs leading-6"
          />
          <span className="text-xs text-muted-foreground">{hint}</span>
        </label>
      </CollapsibleContent>
    </Collapsible>
  )
}
