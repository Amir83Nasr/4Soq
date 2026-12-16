"use client"

import { useEffect, useState } from "react"
import { RefreshCw, Sparkles, Square, Trash2 } from "lucide-react"

import { formatPersianDateTime } from "@workspace/ui/lib/date"
import { formatPersianNumber } from "@workspace/ui/lib/number"
import { Button } from "@workspace/ui/primitives/button"
import { Spinner } from "@workspace/ui/primitives/spinner"
import { toast } from "@workspace/ui/primitives/sonner"

import { ApiRequestError, api, type ProductAnalysisReport } from "@/lib/api"
import {
  clearAITask,
  startAITask,
  stopAITask,
  useAITask,
} from "@/lib/ai-analysis-store"
import { CopyButton } from "@/components/copy-button"
import { AnalysisMarkdown } from "@/components/ai/analysis-markdown"

const GENERATE_ERROR = "تهیه گزارش تحلیلی انجام نشد. دوباره تلاش کنید."
const DELETE_ERROR = "حذف گزارش انجام نشد. دوباره تلاش کنید."

/**
 * AI report for one product. The backend assembles the context and saves the
 * last complete report. Management accounts can generate and delete it; every
 * signed-in account can open the tab and read the saved report.
 */
export function ProductAIAnalysis({
  productId,
  productName,
  canManage,
}: {
  productId: number
  productName: string
  /** Owner/admin generate and delete; viewers only read the saved report. */
  canManage: boolean
}) {
  const taskKey = `product:${productId}`
  const task = useAITask(taskKey)
  const [saved, setSaved] = useState<ProductAnalysisReport | null>(null)
  const [loadingSaved, setLoadingSaved] = useState(true)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleting, setDeleting] = useState(false)

  const busy = task?.status === "running"
  const phase = task?.phase ?? "reading"
  const done = task?.done ?? null
  const error = task?.error ?? null
  const report = task ? task.content : (saved?.content ?? "")
  const generatedAt = task?.generatedAt ?? null

  // The tab is keyed by product, so this runs once per dialog/product.
  useEffect(() => {
    let cancelled = false
    api
      .productAnalysisReport(productId)
      .then((data) => {
        if (cancelled) return
        setSaved(data)
      })
      .catch((err: unknown) => {
        if (cancelled) return
        // No saved report is the normal first-use state; other read failures
        // must not block the generate action.
        if (err instanceof ApiRequestError && err.status === 404) return
      })
      .finally(() => {
        if (!cancelled) setLoadingSaved(false)
      })
    return () => {
      cancelled = true
    }
  }, [productId])

  function start() {
    if (!canManage || busy || loadingSaved) return
    setConfirmDelete(false)
    startAITask(
      taskKey,
      {
        notifyLabel: `گزارش تحلیلی کالای «${productName}»`,
        errorMessage: GENERATE_ERROR,
      },
      (handlers, signal) =>
        api.streamProductAnalysis(productId, handlers, signal)
    )
  }

  function stop() {
    stopAITask(taskKey)
  }

  async function remove() {
    if (busy || deleting) return
    setDeleting(true)
    try {
      await api.deleteProductAnalysisReport(productId)
      clearAITask(taskKey)
      setSaved(null)
      setConfirmDelete(false)
      toast.success("گزارش حذف شد.")
    } catch (err) {
      // A report that never reached the database is only in local state.
      if (err instanceof ApiRequestError && err.status === 404) {
        clearAITask(taskKey)
        setSaved(null)
        setConfirmDelete(false)
        toast.success("گزارش حذف شد.")
        return
      }
      toast.error(err instanceof Error ? err.message : DELETE_ERROR)
    } finally {
      setDeleting(false)
    }
  }

  if (loadingSaved && task === null) {
    return (
      <div
        className="space-y-2 rounded-2xl border border-border/70 bg-muted/20 p-4"
        aria-label="در حال بارگذاری گزارش ذخیره‌شده"
      >
        <div className="h-3 w-1/3 animate-pulse rounded bg-muted" />
        <div className="h-3 w-2/3 animate-pulse rounded bg-muted" />
        <div className="h-3 w-full animate-pulse rounded bg-muted" />
      </div>
    )
  }

  const started = report !== "" || busy || done !== null || error !== null

  return (
    <div className="flex flex-col gap-3">
      {!started ? (
        <div className="flex flex-col items-start gap-3 rounded-2xl border border-border/70 bg-muted/30 p-4">
          <span className="flex size-9 items-center justify-center rounded-xl bg-primary/10 text-primary">
            <Sparkles className="size-4" aria-hidden="true" />
          </span>
          <div className="space-y-1">
            <p className="text-sm font-medium">گزارش تحلیلی {productName}</p>
            <p className="text-xs leading-6 text-muted-foreground">
              {canManage
                ? "فروش ۳۰ روز، موجودی، قیمت رقبا و پیشنهاد خرید را از داده همین لحظه بررسی می‌کند. گزارش پس از پایان ذخیره می‌شود و با باز کردن دوباره کالا باقی می‌ماند."
                : "هنوز گزارش تحلیلی برای این کالا ثبت نشده است. گزارش‌های تحلیلی توسط مدیر ساخته می‌شوند."}
            </p>
          </div>
          {canManage ? (
            <Button
              type="button"
              onClick={() => void start()}
              className="h-10 gap-2"
            >
              <Sparkles className="size-4" aria-hidden="true" />
              تهیه گزارش تحلیلی
            </Button>
          ) : null}
        </div>
      ) : null}

      {started ? (
        <div className="rounded-2xl border border-border/70 bg-background/60">
          <div className="flex flex-wrap items-center gap-2 border-b border-border/70 px-3 py-2">
            <span className="flex items-center gap-1.5 text-xs font-medium">
              <Sparkles className="size-3.5 text-primary" aria-hidden="true" />
              تحلیل هوش مصنوعی
            </span>
            {busy ? (
              <span
                role="status"
                className="flex items-center gap-1.5 text-xs text-muted-foreground"
              >
                <Spinner active />
                {phase === "reading"
                  ? "در حال تحلیل داده…"
                  : "در حال نوشتن گزارش…"}
              </span>
            ) : generatedAt ? (
              <span className="text-xs text-muted-foreground">
                ذخیره‌شده {formatPersianDateTime(generatedAt)} ·{" "}
                {done?.model ?? saved?.model_id ?? "—"}
              </span>
            ) : saved ? (
              <span className="text-xs text-muted-foreground">
                ذخیره‌شده {formatPersianDateTime(saved.generated_at)} ·{" "}
                {saved.model_id}
              </span>
            ) : done ? (
              <span className="text-xs text-muted-foreground">
                {done.model} · {formatPersianNumber(done.latency_ms)} میلی‌ثانیه
              </span>
            ) : null}
            <span className="ms-auto flex items-center gap-1">
              {busy ? (
                <Button
                  type="button"
                  variant="ghost"
                  onClick={stop}
                  className="h-8 gap-1.5 text-xs"
                  aria-label="توقف تولید گزارش"
                >
                  <Square className="size-3" aria-hidden="true" />
                  توقف
                </Button>
              ) : (
                <>
                  {canManage ? (
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() => void start()}
                      className="h-8 gap-1.5 text-xs"
                    >
                      <RefreshCw className="size-3.5" aria-hidden="true" />
                      تولید مجدد
                    </Button>
                  ) : null}
                  <CopyButton
                    text={report}
                    variant="ghost"
                    successMessage="گزارش کپی شد."
                    errorMessage="کپی گزارش انجام نشد."
                    disabled={report === ""}
                    className="h-8 gap-1.5 text-xs"
                  />
                </>
              )}
            </span>
          </div>

          <div className="px-3 py-3">
            {error ? (
              <div className="space-y-2">
                <p role="alert" className="text-xs leading-6 text-destructive">
                  {error}
                </p>
                {canManage ? (
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => void start()}
                    className="h-8 text-xs"
                  >
                    تلاش دوباره
                  </Button>
                ) : null}
              </div>
            ) : null}

            {report !== "" ? (
              <AnalysisMarkdown content={report} streaming={busy} />
            ) : busy ? (
              <div className="space-y-2" aria-hidden="true">
                <div className="h-3 w-2/3 animate-pulse rounded bg-muted" />
                <div className="h-3 w-full animate-pulse rounded bg-muted" />
                <div className="h-3 w-1/2 animate-pulse rounded bg-muted" />
              </div>
            ) : null}

            {!busy && report !== "" ? (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border/70 pt-2">
                <p className="text-[11px] leading-5 text-muted-foreground">
                  این گزارش بر پایه داده همین لحظه است و جای تصمیم نهایی مدیر را
                  نمی‌گیرد.
                </p>
                {canManage && (saved !== null || done !== null) ? (
                  confirmDelete ? (
                    <span className="flex items-center gap-1.5">
                      <Button
                        type="button"
                        variant="destructive"
                        onClick={() => void remove()}
                        disabled={deleting}
                        aria-busy={deleting}
                        className="h-8 gap-1.5 text-xs"
                      >
                        <Trash2 className="size-3.5" aria-hidden="true" />
                        {deleting ? "در حال حذف…" : "تأیید حذف"}
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => setConfirmDelete(false)}
                        disabled={deleting}
                        className="h-8 text-xs"
                      >
                        انصراف
                      </Button>
                    </span>
                  ) : (
                    <Button
                      type="button"
                      variant="destructive"
                      onClick={() => setConfirmDelete(true)}
                      className="h-8 gap-1.5 text-xs"
                    >
                      <Trash2 className="size-3.5" aria-hidden="true" />
                      حذف گزارش
                    </Button>
                  )
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  )
}
