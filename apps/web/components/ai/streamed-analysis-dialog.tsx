"use client"

import Link from "next/link"
import { useEffect, useRef, useState } from "react"
import {
  ArrowRight,
  CalendarDays,
  Check,
  History as HistoryIcon,
  Pencil,
  RefreshCw,
  Save,
  Sparkles,
  Square,
  Trash2,
} from "lucide-react"

import { Button } from "@workspace/ui/primitives/button"
import { Input } from "@workspace/ui/primitives/input"
import { Spinner } from "@workspace/ui/primitives/spinner"
import { toast } from "@workspace/ui/primitives/sonner"
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@workspace/ui/primitives/tabs"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@workspace/ui/primitives/tooltip"
import {
  formatPersianDate,
  formatPersianTime,
  formatPersianWeekday,
} from "@workspace/ui/lib/date"
import {
  ResponsiveDialog,
  ResponsiveDialogContent,
  ResponsiveDialogDescription,
  ResponsiveDialogFooter,
  ResponsiveDialogHeader,
  ResponsiveDialogTitle,
} from "@workspace/ui/primitives/responsive-dialog"

import { useSession } from "@/components/auth/session-provider"
import { isOwner } from "@/lib/session"
import {
  ApiRequestError,
  api,
  type AnalysisHistoryEntry,
  type AnalysisHistoryItem,
  type AnalysisHistoryScope,
  type AnalysisReport,
  type AIStreamHandlers,
} from "@/lib/api"
import { startAITask, stopAITask, useAITask } from "@/lib/ai-analysis-store"
import { CopyButton } from "@/components/copy-button"
import { AnalysisMarkdown } from "@/components/ai/analysis-markdown"
import { DownloadDocxButton } from "@/components/ai/download-docx-button"
import { DownloadPdfButton } from "@/components/ai/download-pdf-button"
import { buildAnalysisExportBaseName } from "@/lib/analysis-docx"

const GENERATE_ERROR = "تحلیل انجام نشد. دوباره تلاش کنید."
const HISTORY_LOAD_ERROR = "خواندن تاریخچه انجام نشد. دوباره تلاش کنید."
const ENTRY_LOAD_ERROR = "خواندن گزارش تاریخچه انجام نشد. دوباره تلاش کنید."
const SAVE_ERROR = "ذخیره گزارش انجام نشد. دوباره تلاش کنید."
const RENAME_ERROR = "تغییر نام گزارش انجام نشد. دوباره تلاش کنید."
const DELETE_ERROR = "حذف گزارش انجام نشد. دوباره تلاش کنید."

function AnalysisDateChip({
  value,
  className,
}: {
  value: Date
  className?: string
}) {
  return (
    <span
      className={`inline-flex flex-wrap items-center gap-x-1.5 gap-y-1 rounded-xl border border-border/70 bg-muted/40 px-2.5 py-1 text-xs text-muted-foreground ${className ?? ""}`}
    >
      <CalendarDays
        className="size-3.5 shrink-0 text-primary"
        aria-hidden="true"
      />
      <span className="font-semibold text-foreground">
        {formatPersianWeekday(value)}
      </span>
      <span aria-hidden="true">·</span>
      <span>{formatPersianDate(value)}</span>
      <span aria-hidden="true">·</span>
      <span>ساعت {formatPersianTime(value)}</span>
    </span>
  )
}

/**
 * Shared owner/admin dialog for one streamed, server-built AI analysis.
 * The caller supplies the saved-report reader and stream starter; the backend
 * owns the context, so a page never sends a prompt or raw data. Opening loads
 * the saved report for this context, and only an explicit regenerate starts a
 * new model call. Generation lives in the shared task store, so closing the
 * dialog or navigating away keeps it running until the user stops it.
 *
 * The modal has two tabs: the current analysis (with an admin-named save
 * action) and a history of saved snapshots for this section.
 */
export function StreamedAnalysisDialog({
  taskKey,
  scope,
  defaultName,
  notifyLabel,
  triggerLabel,
  title,
  loadSaved,
  start,
}: {
  taskKey: string
  scope: AnalysisHistoryScope
  /** Default history entry name — the active date range. */
  defaultName: string
  notifyLabel: string
  triggerLabel: string
  title: string
  /** Last complete report for this context; rejects with 404 when none exists. */
  loadSaved: () => Promise<AnalysisReport>
  start: (handlers: AIStreamHandlers, signal: AbortSignal) => Promise<void>
}) {
  const { role } = useSession()
  const canOpenAiSettings = isOwner(role)
  const [open, setOpen] = useState(false)
  const [tab, setTab] = useState<"current" | "history">("current")
  const [saved, setSaved] = useState<AnalysisReport | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [loadingSaved, setLoadingSaved] = useState(false)
  const loadedRef = useRef(false)
  const loadSeqRef = useRef(0)
  const task = useAITask(taskKey)

  const [saveOpen, setSaveOpen] = useState(false)
  const [saveName, setSaveName] = useState(defaultName)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)

  const [history, setHistory] = useState<AnalysisHistoryItem[] | null>(null)
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [selectedEntry, setSelectedEntry] =
    useState<AnalysisHistoryEntry | null>(null)
  const [entryLoadingId, setEntryLoadingId] = useState<number | null>(null)
  const [entryError, setEntryError] = useState<string | null>(null)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [editName, setEditName] = useState("")
  const [savingName, setSavingName] = useState(false)
  const [renameError, setRenameError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null)

  const busy = task?.status === "running"
  const phase = task?.phase ?? "reading"
  const done = task?.done ?? null
  const error = task?.error ?? loadError
  const report = task
    ? task.content !== "" || busy || task.status === "done"
      ? task.content
      : (saved?.content ?? "")
    : (saved?.content ?? "")
  const generatedAt =
    task?.generatedAt ??
    (task?.done?.generated_at ? new Date(task.done.generated_at) : null) ??
    (saved ? new Date(saved.generated_at) : null)
  const reportModel = done?.model ?? saved?.model_id ?? null
  const canSave =
    !busy && report !== "" && reportModel !== null && generatedAt !== null
  const savedHistoryEntry =
    history !== null && generatedAt !== null && reportModel !== null
      ? (history.find(
          (item) =>
            item.model_id === reportModel &&
            new Date(item.generated_at).getTime() === generatedAt.getTime()
        ) ?? null)
      : null

  useEffect(() => {
    return () => {
      // The dialog may unmount on navigation; only the load sequence is
      // cancelled. A running generation keeps going in the task store.
      loadSeqRef.current += 1
    }
  }, [])

  useEffect(() => {
    if (!open || selectedEntry !== null) return
    let cancelled = false
    setHistoryLoading(true)
    setHistoryError(null)
    api
      .analysisHistory(scope)
      .then((items) => {
        if (cancelled) return
        setHistory(items)
        setHistoryLoading(false)
      })
      .catch((err: unknown) => {
        if (cancelled) return
        setHistoryLoading(false)
        setHistoryError(
          err instanceof ApiRequestError ? err.message : HISTORY_LOAD_ERROR
        )
      })
    return () => {
      cancelled = true
    }
  }, [open, tab, scope, selectedEntry])

  function run() {
    if (busy) return
    startAITask(
      taskKey,
      {
        notifyLabel,
        preserveContent: report !== "",
        initialContent: report,
        errorMessage: GENERATE_ERROR,
      },
      (handlers, signal) => start(handlers, signal)
    )
  }

  async function loadInitialReport() {
    const seq = ++loadSeqRef.current
    setLoadingSaved(true)
    setLoadError(null)
    try {
      const savedReport = await loadSaved()
      if (seq !== loadSeqRef.current) return
      loadedRef.current = true
      setSaved(savedReport)
      setLoadingSaved(false)
    } catch (err) {
      if (seq !== loadSeqRef.current) return
      setLoadingSaved(false)
      if (err instanceof ApiRequestError && err.status === 404) {
        // No saved report yet: stay idle until the user explicitly starts one.
        loadedRef.current = true
        setSaved(null)
        return
      }
      setLoadError(err instanceof Error ? err.message : GENERATE_ERROR)
    }
  }

  function handleOpenChange(next: boolean) {
    if (!next) {
      // Closing never cancels generation; only the explicit stop button does.
      setOpen(false)
      return
    }
    setOpen(true)
    setTab("current")
    setSaveOpen(false)
    setSaveError(null)
    setSelectedEntry(null)
    setEntryError(null)
    setEditingId(null)
    setRenameError(null)
    if (task !== null) return
    if (!loadedRef.current && !loadingSaved && !busy) void loadInitialReport()
  }

  function stop() {
    stopAITask(taskKey)
  }

  function openSaveForm() {
    setSaveName(defaultName)
    setSaveError(null)
    setSaveOpen(true)
  }

  async function saveToHistory() {
    if (!canSave || saving || reportModel === null || generatedAt === null) {
      return
    }
    const name = saveName.trim() || defaultName
    setSaving(true)
    setSaveError(null)
    try {
      const entry = await api.saveAnalysisHistory({
        scope,
        name,
        content: report,
        model_id: reportModel,
        generated_at: generatedAt.toISOString(),
      })
      setSaving(false)
      setSaveOpen(false)
      setSaveName(defaultName)
      setHistory((items) => (items ? [entry, ...items] : [entry]))
      toast.success(`تحلیل «${entry.name}» در تاریخچه ذخیره شد.`)
    } catch (err) {
      setSaving(false)
      setSaveError(err instanceof ApiRequestError ? err.message : SAVE_ERROR)
    }
  }

  async function openHistoryEntry(entryId: number) {
    if (entryLoadingId !== null) return
    cancelRename()
    setEntryLoadingId(entryId)
    setEntryError(null)
    try {
      const entry = await api.analysisHistoryEntry(entryId)
      setSelectedEntry(entry)
    } catch (err) {
      setEntryError(
        err instanceof ApiRequestError ? err.message : ENTRY_LOAD_ERROR
      )
    } finally {
      setEntryLoadingId(null)
    }
  }

  function startRename(entry: { id: number; name: string }) {
    setEditingId(entry.id)
    setEditName(entry.name)
    setRenameError(null)
  }

  function cancelRename() {
    setEditingId(null)
    setEditName("")
    setRenameError(null)
  }

  async function submitRename() {
    if (editingId === null || savingName) return
    const name = editName.trim()
    if (name === "") {
      setRenameError("نام گزارش نمی‌تواند خالی باشد")
      return
    }
    setSavingName(true)
    setRenameError(null)
    try {
      const updated = await api.renameAnalysisHistory(editingId, name)
      setHistory((items) =>
        items
          ? items.map((item) =>
              item.id === updated.id ? { ...item, name: updated.name } : item
            )
          : items
      )
      setSelectedEntry((entry) =>
        entry && entry.id === updated.id
          ? { ...entry, name: updated.name }
          : entry
      )
      setSavingName(false)
      cancelRename()
      toast.success("نام گزارش تغییر کرد.")
    } catch (err) {
      setSavingName(false)
      setRenameError(
        err instanceof ApiRequestError ? err.message : RENAME_ERROR
      )
    }
  }

  async function deleteEntry(entry: { id: number }) {
    if (deleting) return
    setDeleting(true)
    try {
      await api.deleteAnalysisHistory(entry.id)
      setHistory((items) =>
        items ? items.filter((item) => item.id !== entry.id) : items
      )
      setSelectedEntry((selected) =>
        selected && selected.id === entry.id ? null : selected
      )
      if (editingId === entry.id) cancelRename()
      setConfirmDeleteId(null)
      toast.success("گزارش از تاریخچه حذف شد.")
    } catch (err) {
      toast.error(err instanceof ApiRequestError ? err.message : DELETE_ERROR)
    } finally {
      setDeleting(false)
    }
  }

  function renderDeleteAction(entry: { id: number }) {
    if (confirmDeleteId === entry.id) {
      return (
        <span className="flex items-center gap-1">
          <Button
            type="button"
            variant="destructive"
            size="sm"
            disabled={deleting}
            aria-busy={deleting}
            onClick={() => void deleteEntry(entry)}
            className="h-9 sm:h-8"
          >
            {deleting ? "در حال حذف…" : "تأیید حذف"}
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={deleting}
            onClick={() => setConfirmDeleteId(null)}
            className="h-9 sm:h-8"
          >
            انصراف
          </Button>
        </span>
      )
    }
    return renderHistoryActionButton({
      label: "حذف",
      icon: <Trash2 className="size-3.5" aria-hidden="true" />,
      onAction: () => setConfirmDeleteId(entry.id),
      disabled: savingName || deleting,
      destructive: true,
    })
  }

  function formatHistoryTime(value: string): string {
    const date = new Date(value)
    return `${formatPersianWeekday(date)} · ${formatPersianDate(date)} · ساعت ${formatPersianTime(date)}`
  }

  function renderRenameForm() {
    return (
      <form
        onSubmit={(event) => {
          event.preventDefault()
          void submitRename()
        }}
        className="space-y-2 rounded-2xl border border-border/70 bg-background/60 p-3"
      >
        <label
          htmlFor={`analysis-history-rename-${editingId}`}
          className="block text-xs font-medium"
        >
          نام جدید گزارش
        </label>
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <Input
            id={`analysis-history-rename-${editingId}`}
            value={editName}
            onChange={(event) => setEditName(event.target.value)}
            maxLength={200}
            disabled={savingName}
            aria-invalid={renameError !== null}
            autoFocus
            className="h-10 sm:h-8"
          />
          <div className="flex items-center gap-2">
            <Button
              type="submit"
              disabled={savingName}
              aria-busy={savingName}
              className="h-10 gap-1.5 sm:h-8"
            >
              {savingName ? (
                <Spinner active className="size-3.5" />
              ) : (
                <Save className="size-3.5" aria-hidden="true" />
              )}
              ذخیره
            </Button>
            <Button
              type="button"
              variant="ghost"
              onClick={cancelRename}
              disabled={savingName}
              className="h-10 sm:h-8"
            >
              انصراف
            </Button>
          </div>
        </div>
        {renameError ? (
          <p role="alert" className="text-xs leading-6 text-destructive">
            {renameError}
          </p>
        ) : null}
      </form>
    )
  }

  function renderHistoryActionButton({
    label,
    icon,
    onAction,
    disabled,
    destructive = false,
  }: {
    label: string
    icon: React.ReactNode
    onAction: () => void
    disabled: boolean
    destructive?: boolean
  }) {
    return (
      <Tooltip>
        <TooltipTrigger
          render={
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={onAction}
              disabled={disabled}
              aria-label={label}
              className={
                destructive
                  ? "text-destructive hover:text-destructive"
                  : undefined
              }
            />
          }
        >
          {icon}
        </TooltipTrigger>
        <TooltipContent side="top">{label}</TooltipContent>
      </Tooltip>
    )
  }

  return (
    <>
      <Button
        type="button"
        onClick={() => handleOpenChange(true)}
        aria-busy={busy}
        className="h-11 gap-2 md:h-8"
      >
        {busy ? (
          <Spinner active className="size-4" />
        ) : (
          <Sparkles className="size-4" aria-hidden="true" />
        )}
        {busy ? "در حال تحلیل…" : triggerLabel}
      </Button>

      <ResponsiveDialog open={open} onOpenChange={handleOpenChange}>
        <ResponsiveDialogContent
          aria-label={title}
          className="sm:flex sm:h-[90dvh] sm:max-h-[90dvh] sm:max-w-5xl sm:flex-col sm:overflow-hidden lg:max-w-6xl"
        >
          <ResponsiveDialogHeader className="shrink-0 pe-8">
            <ResponsiveDialogTitle className="flex items-center gap-2">
              <Sparkles className="size-4 text-primary" aria-hidden="true" />
              {title}
            </ResponsiveDialogTitle>
            {tab === "current" ? (
              <ResponsiveDialogDescription className="w-fit">
                {generatedAt ? (
                  <AnalysisDateChip value={generatedAt} className="mt-1" />
                ) : (
                  <span className="mt-1 inline-flex rounded-xl border border-border/70 bg-muted/40 px-2.5 py-1 text-xs text-muted-foreground">
                    —
                  </span>
                )}
              </ResponsiveDialogDescription>
            ) : null}
          </ResponsiveDialogHeader>

          <Tabs
            value={tab}
            onValueChange={(value) => {
              const next = value === "history" ? "history" : "current"
              setTab(next)
              if (next === "history") {
                setSaveOpen(false)
              } else {
                setSelectedEntry(null)
                cancelRename()
              }
            }}
            className="gap-3 sm:min-h-0 sm:flex-1"
          >
            <TabsList aria-label="بخش‌های تحلیل" className="shrink-0 self-start">
              <TabsTrigger value="current">
                <Sparkles className="size-3.5" aria-hidden="true" />
                تحلیل
              </TabsTrigger>
              <TabsTrigger value="history">
                <HistoryIcon className="size-3.5" aria-hidden="true" />
                تاریخچه
              </TabsTrigger>
            </TabsList>

            <TabsContent
              value="current"
              className="flex flex-col gap-3 sm:min-h-0 sm:flex-1"
            >
              <div className="no-scrollbar max-h-[65vh] min-h-24 overflow-y-auto rounded-2xl border border-border bg-muted/80 p-4 sm:max-h-none sm:min-h-0 sm:flex-1">
                {loadingSaved && task === null ? (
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
                    <p
                      role="alert"
                      className="text-xs leading-6 text-destructive"
                    >
                      {error}
                    </p>
                    <p className="text-[11px] leading-5 text-muted-foreground">
                      اگر مدل هوش مصنوعی تنظیم نشده است،{" "}
                      {canOpenAiSettings ? (
                        <>
                          از{" "}
                          <Link
                            href="/settings/ai"
                            className="underline underline-offset-4"
                          >
                            تنظیمات هوش مصنوعی
                          </Link>{" "}
                          آن را کامل کنید.
                        </>
                      ) : (
                        "آن را از طریق سوپر ادمین کامل کنید."
                      )}
                    </p>
                  </div>
                ) : null}

                {report !== "" ? (
                  <AnalysisMarkdown content={report} streaming={busy} />
                ) : null}

                {!loadingSaved && !busy && report === "" && error === null ? (
                  <p className="text-xs text-muted-foreground">
                    هنوز تحلیلی برای این بخش تولید نشده است. با دکمه «شروع
                    تحلیل» آن را بسازید.
                  </p>
                ) : null}
              </div>

              {saveOpen ? (
                <div className="space-y-2 rounded-2xl border border-border/70 bg-muted/20 p-3">
                  <label
                    htmlFor={`analysis-save-name-${taskKey}`}
                    className="block text-xs font-medium"
                  >
                    نام گزارش برای ذخیره در تاریخچه
                  </label>
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                    <Input
                      id={`analysis-save-name-${taskKey}`}
                      value={saveName}
                      onChange={(event) => setSaveName(event.target.value)}
                      placeholder={defaultName}
                      maxLength={200}
                      disabled={saving}
                      aria-invalid={saveError !== null}
                      className="h-10 sm:h-8"
                    />
                    <div className="flex items-center gap-2">
                      <Button
                        type="button"
                        onClick={() => void saveToHistory()}
                        disabled={saving || !canSave}
                        aria-busy={saving}
                        className="h-10 gap-1.5 sm:h-8"
                      >
                        {saving ? (
                          <Spinner active className="size-3.5" />
                        ) : (
                          <Save className="size-3.5" aria-hidden="true" />
                        )}
                        ذخیره
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        onClick={() => setSaveOpen(false)}
                        disabled={saving}
                        className="h-10 sm:h-8"
                      >
                        انصراف
                      </Button>
                    </div>
                  </div>
                  {saveError ? (
                    <p
                      role="alert"
                      className="text-xs leading-6 text-destructive"
                    >
                      {saveError}
                    </p>
                  ) : null}
                </div>
              ) : null}

              <ResponsiveDialogFooter className="shrink-0 sm:justify-end">
                <div className="flex flex-wrap items-center gap-2">
                  {loadingSaved && task === null ? null : busy ? (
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
                      <CopyButton
                        text={report}
                        label="کپی متن"
                        successMessage="تحلیل کپی شد."
                        errorMessage="کپی تحلیل انجام نشد."
                        disabled={report === ""}
                        className="h-11 gap-1.5 sm:h-8"
                      />
                      <DownloadDocxButton
                        title={title}
                        content={report}
                        generatedAt={generatedAt}
                        fileName={buildAnalysisExportBaseName(
                          scope,
                          generatedAt
                        )}
                        disabled={report === ""}
                        className="h-11 gap-1.5 sm:h-8"
                      />
                      <DownloadPdfButton
                        title={title}
                        content={report}
                        generatedAt={generatedAt}
                        fileName={buildAnalysisExportBaseName(
                          scope,
                          generatedAt
                        )}
                        disabled={report === ""}
                        className="h-11 gap-1.5 sm:h-8"
                      />
                      <Button
                        type="button"
                        variant={report === "" ? "default" : "outline"}
                        onClick={run}
                        className="h-11 gap-1.5 sm:h-8"
                      >
                        {report === "" ? (
                          <Sparkles className="size-3.5" aria-hidden="true" />
                        ) : (
                          <RefreshCw className="size-3.5" aria-hidden="true" />
                        )}
                        {report === "" ? "شروع تحلیل" : "تولید مجدد"}
                      </Button>
                      {canSave ? (
                        savedHistoryEntry ? (
                          <Button
                            type="button"
                            variant="outline"
                            disabled
                            className="h-11 gap-1.5 sm:h-8"
                          >
                            <Check className="size-3.5" aria-hidden="true" />
                            ذخیره‌شده در تاریخچه
                          </Button>
                        ) : (
                          <Button
                            type="button"
                            variant="outline"
                            onClick={openSaveForm}
                            disabled={saveOpen}
                            className="h-11 gap-1.5 sm:h-8"
                          >
                            <Save className="size-3.5" aria-hidden="true" />
                            ذخیره در تاریخچه
                          </Button>
                        )
                      ) : null}
                    </>
                  )}
                </div>
              </ResponsiveDialogFooter>
            </TabsContent>

            <TabsContent
              value="history"
              className="flex flex-col gap-3 sm:min-h-0 sm:flex-1"
            >
              {selectedEntry !== null ? (
                <>
                  <div className="flex max-h-[70vh] min-h-32 flex-col gap-3 rounded-2xl border border-border/70 bg-muted/20 p-3 sm:max-h-none sm:min-h-0 sm:flex-1 sm:p-4">
                    <div className="shrink-0 space-y-1">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-sm font-semibold">
                          {selectedEntry.name}
                        </p>
                        <div className="flex items-center gap-1">
                          {renderHistoryActionButton({
                            label: "تغییر نام",
                            icon: (
                              <Pencil className="size-3.5" aria-hidden="true" />
                            ),
                            onAction: () => startRename(selectedEntry),
                            disabled: savingName || deleting,
                          })}
                          {renderDeleteAction(selectedEntry)}
                        </div>
                      </div>
                      <AnalysisDateChip
                        value={new Date(selectedEntry.generated_at)}
                      />
                    </div>
                    {editingId === selectedEntry.id ? (
                      <div className="shrink-0">{renderRenameForm()}</div>
                    ) : null}
                    <div className="no-scrollbar min-h-0 flex-1 overflow-y-auto rounded-2xl border border-border bg-muted/80 p-3">
                      <AnalysisMarkdown content={selectedEntry.content} />
                    </div>
                  </div>
                  <ResponsiveDialogFooter className="shrink-0 sm:justify-end">
                    <div className="flex flex-wrap items-center gap-2">
                      <CopyButton
                        text={selectedEntry.content}
                        label="کپی متن"
                        successMessage="متن تحلیل کپی شد."
                        errorMessage="کپی تحلیل انجام نشد."
                        className="h-11 gap-1.5 sm:h-8"
                      />
                      <DownloadDocxButton
                        title={title}
                        subtitle={selectedEntry.name}
                        content={selectedEntry.content}
                        generatedAt={new Date(selectedEntry.generated_at)}
                        fileName={buildAnalysisExportBaseName(
                          scope,
                          new Date(selectedEntry.generated_at),
                          selectedEntry.id
                        )}
                        className="h-11 gap-1.5 sm:h-8"
                      />
                      <DownloadPdfButton
                        title={title}
                        subtitle={selectedEntry.name}
                        content={selectedEntry.content}
                        generatedAt={new Date(selectedEntry.generated_at)}
                        fileName={buildAnalysisExportBaseName(
                          scope,
                          new Date(selectedEntry.generated_at),
                          selectedEntry.id
                        )}
                        className="h-11 gap-1.5 sm:h-8"
                      />
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => {
                          cancelRename()
                          setSelectedEntry(null)
                        }}
                        className="h-11 gap-1.5 sm:h-8"
                      >
                        <ArrowRight className="size-3.5" aria-hidden="true" />
                        بازگشت به تاریخچه
                      </Button>
                    </div>
                  </ResponsiveDialogFooter>
                </>
              ) : (
                <>
                  {entryError ? (
                    <p
                      role="alert"
                      className="text-xs leading-6 text-destructive"
                    >
                      {entryError}
                    </p>
                  ) : null}
                  <div className="no-scrollbar max-h-[65vh] min-h-24 overflow-y-auto rounded-2xl border border-border/70 bg-muted/20 p-3 sm:max-h-none sm:min-h-0 sm:flex-1">
                    {historyLoading && history === null ? (
                      <p
                        role="status"
                        className="flex items-center gap-2 text-xs text-muted-foreground"
                      >
                        <Spinner active />
                        در حال بارگذاری تاریخچه…
                      </p>
                    ) : null}
                    {historyError ? (
                      <p
                        role="alert"
                        className="text-xs leading-6 text-destructive"
                      >
                        {historyError}
                      </p>
                    ) : null}
                    {history !== null && history.length === 0 ? (
                      <p className="text-xs text-muted-foreground">
                        هنوز گزارشی در تاریخچه ذخیره نشده است. از تب «تحلیل»
                        می‌توانید گزارش فعلی را با یک نام ذخیره کنید.
                      </p>
                    ) : null}
                    {history !== null && history.length > 0 ? (
                      <ul className="flex flex-col gap-2">
                        {history.map((item) => (
                          <li
                            key={item.id}
                            className={
                              editingId === item.id
                                ? undefined
                                : "rounded-xl border border-border/70 bg-background/60"
                            }
                          >
                            {editingId === item.id ? (
                              renderRenameForm()
                            ) : (
                              <div className="flex items-center gap-2 px-3 py-2">
                                <button
                                  type="button"
                                  onClick={() => void openHistoryEntry(item.id)}
                                  disabled={entryLoadingId !== null || deleting}
                                  className="flex min-w-0 flex-1 items-center justify-between gap-3 rounded-lg text-start focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:opacity-60"
                                >
                                  <span className="min-w-0 space-y-0.5">
                                    <span className="block truncate text-sm font-medium">
                                      {item.name}
                                    </span>
                                    <span className="block text-[11px] text-muted-foreground">
                                      ساخته‌شده:{" "}
                                      {formatHistoryTime(item.generated_at)}
                                    </span>
                                  </span>
                                  {entryLoadingId === item.id ? (
                                    <Spinner active className="size-4" />
                                  ) : null}
                                </button>
                                <div className="flex shrink-0 items-center gap-1">
                                  {renderHistoryActionButton({
                                    label: "تغییر نام",
                                    icon: (
                                      <Pencil
                                        className="size-3.5"
                                        aria-hidden="true"
                                      />
                                    ),
                                    onAction: () => startRename(item),
                                    disabled: deleting,
                                  })}
                                  {renderDeleteAction(item)}
                                </div>
                              </div>
                            )}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </div>
                </>
              )}
            </TabsContent>
          </Tabs>
        </ResponsiveDialogContent>
      </ResponsiveDialog>
    </>
  )
}
