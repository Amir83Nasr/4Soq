"use client"

import Link from "next/link"
import { useEffect, useRef, useState } from "react"
import { Copy, RefreshCw, Sparkles, Square } from "lucide-react"

import { Button } from "@workspace/ui/primitives/button"
import { Spinner } from "@workspace/ui/primitives/spinner"
import { toast } from "@workspace/ui/primitives/sonner"
import { formatPersianDateTime } from "@workspace/ui/lib/date"
import { formatPersianNumber } from "@workspace/ui/lib/number"
import {
  ResponsiveDialog,
  ResponsiveDialogContent,
  ResponsiveDialogDescription,
  ResponsiveDialogFooter,
  ResponsiveDialogHeader,
  ResponsiveDialogTitle,
} from "@workspace/ui/primitives/responsive-dialog"

import {
  ApiRequestError,
  type AIStreamDone,
  type AIStreamHandlers,
  type AnalysisReport,
} from "@/lib/api"
import { copyTextToClipboard } from "@/lib/clipboard"

const GENERATE_ERROR = "تحلیل انجام نشد. دوباره تلاش کنید."

type Phase = "idle" | "reading" | "writing"

/**
 * Shared owner/admin dialog for one streamed, server-built AI analysis.
 * The caller supplies the saved-report reader and stream starter; the backend
 * owns the context, so a page never sends a prompt or raw data. Opening loads
 * the saved report for this context, and only an explicit regenerate starts a
 * new model call.
 */
export function StreamedAnalysisDialog({
  triggerLabel,
  title,
  description,
  loadSaved,
  start,
}: {
  triggerLabel: string
  title: string
  description: React.ReactNode
  /** Last complete report for this context; rejects with 404 when none exists. */
  loadSaved: () => Promise<AnalysisReport>
  start: (handlers: AIStreamHandlers, signal: AbortSignal) => Promise<void>
}) {
  const [open, setOpen] = useState(false)
  const [report, setReport] = useState("")
  const [saved, setSaved] = useState<AnalysisReport | null>(null)
  const [done, setDone] = useState<AIStreamDone | null>(null)
  const [generatedAt, setGeneratedAt] = useState<Date | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [phase, setPhase] = useState<Phase>("idle")
  const [loadingSaved, setLoadingSaved] = useState(false)
  const controllerRef = useRef<AbortController | null>(null)
  const openRef = useRef(false)
  const loadedRef = useRef(false)
  const loadSeqRef = useRef(0)
  const busy = phase !== "idle"

  useEffect(() => {
    return () => {
      openRef.current = false
      loadSeqRef.current += 1
      controllerRef.current?.abort()
    }
  }, [])

  async function run() {
    if (busy) return
    const controller = new AbortController()
    controllerRef.current = controller
    const startedAt = new Date()
    let firstChunk = true
    setPhase("reading")
    setError(null)
    setDone(null)
    try {
      await start(
        {
          onDelta: (chunk) => {
            setPhase("writing")
            // Keep the previous text visible while regenerating; replace it
            // only when the new reply starts arriving.
            if (firstChunk) {
              firstChunk = false
              setSaved(null)
              setGeneratedAt(startedAt)
              setReport(chunk)
              return
            }
            setReport((previous) => previous + chunk)
          },
          onDone: (result) => {
            setDone(result)
            setGeneratedAt(
              result.generated_at ? new Date(result.generated_at) : new Date()
            )
          },
        },
        controller.signal
      )
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return
      setError(err instanceof Error ? err.message : GENERATE_ERROR)
    } finally {
      if (controllerRef.current === controller) controllerRef.current = null
      setPhase("idle")
    }
  }

  async function loadInitialReport() {
    const seq = ++loadSeqRef.current
    setLoadingSaved(true)
    setError(null)
    try {
      const savedReport = await loadSaved()
      if (seq !== loadSeqRef.current) return
      loadedRef.current = true
      setSaved(savedReport)
      setReport(savedReport.content)
      setGeneratedAt(new Date(savedReport.generated_at))
      setDone(null)
      setLoadingSaved(false)
    } catch (err) {
      if (seq !== loadSeqRef.current) return
      setLoadingSaved(false)
      if (err instanceof ApiRequestError && err.status === 404) {
        loadedRef.current = true
        if (openRef.current) void run()
        return
      }
      setError(err instanceof Error ? err.message : GENERATE_ERROR)
    }
  }

  function handleOpenChange(next: boolean) {
    if (!next) {
      controllerRef.current?.abort()
      openRef.current = false
      setOpen(false)
      return
    }
    openRef.current = true
    setOpen(true)
    if (!loadedRef.current) {
      if (!loadingSaved && !busy) void loadInitialReport()
      return
    }
    // A previous open closed before generation started; start it now.
    if (report === "" && error === null && !busy && !loadingSaved) void run()
  }

  function stop() {
    controllerRef.current?.abort()
  }

  async function copy() {
    try {
      await copyTextToClipboard(report)
      toast.success("تحلیل کپی شد.")
    } catch {
      toast.error("کپی تحلیل انجام نشد.")
    }
  }

  return (
    <>
      <Button
        type="button"
        onClick={() => handleOpenChange(true)}
        className="h-11 gap-2 md:h-8"
      >
        <Sparkles className="size-4" aria-hidden="true" />
        {triggerLabel}
      </Button>

      <ResponsiveDialog open={open} onOpenChange={handleOpenChange}>
        <ResponsiveDialogContent aria-label={title} className="sm:max-w-4xl">
          <ResponsiveDialogHeader className="pe-8">
            <ResponsiveDialogTitle className="flex items-center gap-2">
              <Sparkles className="size-4 text-primary" aria-hidden="true" />
              {title}
            </ResponsiveDialogTitle>
            <ResponsiveDialogDescription>
              {description}
              <span className="mt-1 block text-xs">
                تاریخ و ساعت تحلیل:{" "}
                {generatedAt ? formatPersianDateTime(generatedAt) : "—"}
              </span>
            </ResponsiveDialogDescription>
          </ResponsiveDialogHeader>

          <div className="max-h-[65vh] min-h-24 overflow-y-auto rounded-2xl border border-border/70 bg-muted/20 p-3">
            {loadingSaved ? (
              <p
                role="status"
                className="flex items-center gap-2 text-xs text-muted-foreground"
              >
                <Spinner active />
                در حال بارگذاری گزارش ذخیره‌شده…
              </p>
            ) : null}

            {busy ? (
              <p
                role="status"
                className="flex items-center gap-2 text-xs text-muted-foreground"
              >
                <Spinner active />
                {phase === "reading"
                  ? "در حال تحلیل داده‌ها… (ممکن است تا یک دقیقه طول بکشد)"
                  : "در حال نوشتن تحلیل…"}
              </p>
            ) : null}

            {error ? (
              <div className="space-y-2">
                <p role="alert" className="text-xs leading-6 text-destructive">
                  {error}
                </p>
                <p className="text-[11px] leading-5 text-muted-foreground">
                  اگر مدل هوش مصنوعی تنظیم نشده است، از{" "}
                  <Link
                    href="/settings/ai"
                    className="underline underline-offset-4"
                  >
                    تنظیمات هوش مصنوعی
                  </Link>{" "}
                  آن را کامل کنید.
                </p>
              </div>
            ) : null}

            {report !== "" ? (
              <div
                dir="rtl"
                className="text-[13px] leading-7 whitespace-pre-wrap"
              >
                {report}
                {busy ? (
                  <span
                    aria-hidden="true"
                    className="ms-0.5 inline-block h-4 w-1 animate-pulse bg-primary align-middle"
                  />
                ) : null}
              </div>
            ) : null}

            {!loadingSaved && !busy && report === "" && error === null ? (
              <p className="text-xs text-muted-foreground">
                تحلیلی برای نمایش وجود ندارد.
              </p>
            ) : null}
          </div>

          <ResponsiveDialogFooter className="sm:justify-between">
            <p className="text-[11px] leading-5 text-muted-foreground">
              {done
                ? `${done.model} · ${formatPersianNumber(done.latency_ms)} میلی‌ثانیه`
                : saved
                  ? `ذخیره‌شده · ${saved.model_id}`
                  : loadingSaved
                    ? "در حال خواندن گزارش ذخیره‌شده…"
                    : "تولید تحلیل ممکن است تا یک دقیقه طول بکشد."}
            </p>
            <div className="flex items-center gap-2">
              {loadingSaved ? null : busy ? (
                <Button
                  type="button"
                  variant="ghost"
                  onClick={stop}
                  className="h-11 gap-1.5 sm:h-8"
                >
                  <Square className="size-3" aria-hidden="true" />
                  توقف
                </Button>
              ) : (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => void run()}
                    className="h-11 gap-1.5 sm:h-8"
                  >
                    <RefreshCw className="size-3.5" aria-hidden="true" />
                    تولید مجدد
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={() => void copy()}
                    disabled={report === ""}
                    className="h-11 gap-1.5 sm:h-8"
                  >
                    <Copy className="size-3.5" aria-hidden="true" />
                    کپی
                  </Button>
                </>
              )}
            </div>
          </ResponsiveDialogFooter>
        </ResponsiveDialogContent>
      </ResponsiveDialog>
    </>
  )
}
