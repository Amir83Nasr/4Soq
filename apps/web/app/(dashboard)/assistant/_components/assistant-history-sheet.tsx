"use client"

import { useEffect, useRef, useState } from "react"
import {
  Check,
  History,
  MessageSquareText,
  MoreHorizontal,
  Pencil,
  RefreshCw,
  Search,
  Trash2,
  X,
} from "lucide-react"

import {
  formatPersianDate,
  formatPersianTime,
  formatPersianWeekday,
} from "@workspace/ui/lib/date"
import { Button } from "@workspace/ui/primitives/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@workspace/ui/primitives/dropdown-menu"
import { Input } from "@workspace/ui/primitives/input"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@workspace/ui/primitives/sheet"
import { Skeleton } from "@workspace/ui/primitives/skeleton"
import { toast } from "@workspace/ui/primitives/sonner"
import { Spinner } from "@workspace/ui/primitives/spinner"
import { cn } from "@workspace/ui/lib/utils"

import {
  api,
  ApiRequestError,
  type AssistantConversation,
  type AssistantConversationItem,
} from "@/lib/api"

const MAX_TITLE_LENGTH = 200
const LOAD_ERROR = "بارگذاری تاریخچه گفتگوها انجام نشد؛ دوباره تلاش کنید."
const OPEN_ERROR = "باز کردن گفتگو انجام نشد؛ دوباره تلاش کنید."
const RENAME_ERROR = "تغییر نام گفتگو انجام نشد؛ دوباره تلاش کنید."
const DELETE_ERROR = "حذف گفتگو انجام نشد؛ دوباره تلاش کنید."

interface AssistantHistorySheetProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  activeConversationId: number | null
  hasUnsavedMessages: boolean
  onSelectConversation: (conversation: AssistantConversation) => void
  onRenamed: (conversationId: number, title: string) => void
  onDeleted: (conversationId: number) => void
}

function formatUpdatedAt(value: string): string {
  const date = new Date(value)
  return `${formatPersianWeekday(date)} · ${formatPersianDate(date)} · ${formatPersianTime(date)}`
}

export function AssistantHistorySheet({
  open,
  onOpenChange,
  activeConversationId,
  hasUnsavedMessages,
  onSelectConversation,
  onRenamed,
  onDeleted,
}: AssistantHistorySheetProps) {
  const [items, setItems] = useState<AssistantConversationItem[]>([])
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [query, setQuery] = useState("")
  const [refreshTick, setRefreshTick] = useState(0)

  const [openingId, setOpeningId] = useState<number | null>(null)
  const [pendingSwitchId, setPendingSwitchId] = useState<number | null>(null)

  const [editingId, setEditingId] = useState<number | null>(null)
  const [editTitle, setEditTitle] = useState("")
  const [savingTitle, setSavingTitle] = useState(false)
  const [renameError, setRenameError] = useState<string | null>(null)

  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null)
  const [deletingId, setDeletingId] = useState<number | null>(null)

  const fetchSeqRef = useRef(0)

  useEffect(() => {
    if (!open) return
    const seq = ++fetchSeqRef.current
    const timer = window.setTimeout(
      () => {
        setLoading(true)
        setLoadError(null)
        api
          .assistantConversations(query)
          .then((rows) => {
            if (seq !== fetchSeqRef.current) return
            setItems(rows)
            setLoading(false)
          })
          .catch((err: unknown) => {
            if (seq !== fetchSeqRef.current) return
            setLoading(false)
            setLoadError(
              err instanceof ApiRequestError ? err.message : LOAD_ERROR
            )
          })
      },
      query.trim() ? 180 : 0
    )
    return () => {
      window.clearTimeout(timer)
    }
  }, [open, query, refreshTick])

  function handleOpenChange(next: boolean) {
    if (!next) {
      setEditingId(null)
      setRenameError(null)
      setConfirmDeleteId(null)
      setPendingSwitchId(null)
    }
    onOpenChange(next)
  }

  function startRename(item: AssistantConversationItem) {
    setEditingId(item.id)
    setEditTitle(item.title)
    setRenameError(null)
    setConfirmDeleteId(null)
    setPendingSwitchId(null)
  }

  function cancelRename() {
    setEditingId(null)
    setEditTitle("")
    setRenameError(null)
  }

  async function submitRename() {
    if (editingId === null || savingTitle) return
    const trimmed = editTitle.trim()
    if (!trimmed) {
      setRenameError("عنوان گفتگو نمی‌تواند خالی باشد.")
      return
    }
    setSavingTitle(true)
    setRenameError(null)
    try {
      const updated = await api.renameAssistantConversation(editingId, trimmed)
      setItems((prev) =>
        prev
          .map((item) => (item.id === updated.id ? updated : item))
          .sort(
            (a, b) =>
              new Date(b.updated_at).getTime() -
              new Date(a.updated_at).getTime()
          )
      )
      onRenamed(updated.id, updated.title)
      cancelRename()
      toast.success("نام گفتگو تغییر کرد.")
    } catch (err) {
      setRenameError(
        err instanceof ApiRequestError ? err.message : RENAME_ERROR
      )
    } finally {
      setSavingTitle(false)
    }
  }

  async function openConversation(conversationId: number) {
    if (openingId !== null) return
    setOpeningId(conversationId)
    try {
      const conversation = await api.assistantConversation(conversationId)
      onSelectConversation(conversation)
      setPendingSwitchId(null)
      onOpenChange(false)
    } catch (err) {
      toast.error(err instanceof ApiRequestError ? err.message : OPEN_ERROR)
    } finally {
      setOpeningId(null)
    }
  }

  function handleSelectItem(item: AssistantConversationItem) {
    if (editingId === item.id || deletingId === item.id) return
    if (item.id === activeConversationId) {
      onOpenChange(false)
      return
    }
    if (hasUnsavedMessages && pendingSwitchId !== item.id) {
      setPendingSwitchId(item.id)
      setConfirmDeleteId(null)
      return
    }
    void openConversation(item.id)
  }

  async function deleteConversation(conversationId: number) {
    if (deletingId !== null) return
    setDeletingId(conversationId)
    try {
      await api.deleteAssistantConversation(conversationId)
      setItems((prev) => prev.filter((item) => item.id !== conversationId))
      if (editingId === conversationId) cancelRename()
      setConfirmDeleteId(null)
      setPendingSwitchId((current) =>
        current === conversationId ? null : current
      )
      onDeleted(conversationId)
      toast.success("گفتگو از تاریخچه حذف شد.")
    } catch (err) {
      toast.error(err instanceof ApiRequestError ? err.message : DELETE_ERROR)
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <Sheet open={open} onOpenChange={handleOpenChange}>
      <SheetContent
        side="left"
        className="w-full gap-0 p-0 sm:max-w-md"
        aria-label="تاریخچه گفتگوهای دستیار"
      >
        <SheetHeader className="border-b border-border/70 px-5 pt-5 pb-4 text-start">
          <div className="flex items-center gap-2 pe-8">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
              <History className="size-4" aria-hidden="true" />
            </span>
            <SheetTitle className="text-base font-bold">
              تاریخچه گفتگوها
            </SheetTitle>
          </div>
          <SheetDescription className="text-xs leading-5">
            گفتگوهای ذخیره‌شده حساب کاربری شما؛ با انتخاب هر مورد می‌توانید آن را
            ببینید و ادامه دهید.
          </SheetDescription>
          <div className="relative mt-2">
            <Search
              className="pointer-events-none absolute inset-s-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
              aria-hidden="true"
            />
            <Input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="جستجو در عنوان گفتگوها…"
              aria-label="جستجو در عنوان گفتگوها"
              className="h-9 rounded-xl ps-9 pe-9"
            />
            {query ? (
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                onClick={() => setQuery("")}
                aria-label="پاک کردن جستجو"
                className="absolute inset-e-1 top-1/2 size-7 -translate-y-1/2 rounded-lg"
              >
                <X className="size-3.5" aria-hidden="true" />
              </Button>
            ) : null}
          </div>
        </SheetHeader>

        <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3">
          {loading ? (
            <div className="space-y-1.5" aria-label="در حال بارگذاری تاریخچه">
              {Array.from({ length: 5 }, (_, index) => (
                <div
                  key={index}
                  className="space-y-1.5 rounded-xl border border-border/60 px-3 py-2.5"
                >
                  <Skeleton className="h-3.5 w-3/4" />
                  <Skeleton className="h-2.5 w-2/5" />
                </div>
              ))}
            </div>
          ) : loadError ? (
            <div
              role="alert"
              className="flex flex-col items-center gap-3 rounded-2xl border border-destructive/30 bg-destructive/5 px-4 py-8 text-center"
            >
              <p className="text-sm text-destructive">{loadError}</p>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setRefreshTick((tick) => tick + 1)}
              >
                <RefreshCw className="size-3.5" aria-hidden="true" />
                تلاش دوباره
              </Button>
            </div>
          ) : items.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-2.5 rounded-2xl border border-dashed border-border px-4 py-12 text-center">
              <span className="flex size-11 items-center justify-center rounded-2xl bg-muted text-muted-foreground">
                <MessageSquareText className="size-5" aria-hidden="true" />
              </span>
              <p className="text-sm font-medium">
                {query.trim()
                  ? "گفتگویی با این عنوان پیدا نشد."
                  : "هنوز گفتگویی ذخیره نکرده‌اید."}
              </p>
              <p className="max-w-xs text-xs leading-5 text-muted-foreground">
                {query.trim()
                  ? "عبارت جستجو را تغییر دهید یا پاک کنید."
                  : "وقتی گفتگویی را با دستیار شروع کردید، از دکمه «ذخیره گفتگو» آن را نگه دارید."}
              </p>
            </div>
          ) : (
            <ul className="space-y-1.5" aria-label="لیست گفتگوهای ذخیره‌شده">
              {items.map((item) => {
                const isActive = item.id === activeConversationId
                const isEditing = editingId === item.id
                const isConfirmingDelete = confirmDeleteId === item.id
                const isDeleting = deletingId === item.id
                const isOpening = openingId === item.id
                const isPendingSwitch = pendingSwitchId === item.id

                return (
                  <li
                    key={item.id}
                    className={cn(
                      "rounded-xl border transition-colors",
                      isActive
                        ? "border-primary/40 bg-primary/5"
                        : "border-transparent bg-card/60 hover:border-border/70 hover:bg-muted/50"
                    )}
                  >
                    {isEditing ? (
                      <form
                        onSubmit={(event) => {
                          event.preventDefault()
                          void submitRename()
                        }}
                        className="space-y-2 p-2.5"
                      >
                        <label
                          htmlFor={`assistant-rename-${item.id}`}
                          className="block text-xs font-medium"
                        >
                          نام جدید گفتگو
                        </label>
                        <Input
                          id={`assistant-rename-${item.id}`}
                          value={editTitle}
                          onChange={(event) => {
                            setEditTitle(event.target.value)
                            if (renameError) setRenameError(null)
                          }}
                          maxLength={MAX_TITLE_LENGTH}
                          disabled={savingTitle}
                          aria-invalid={renameError !== null}
                          autoFocus
                          className="h-8 rounded-lg text-xs"
                        />
                        {renameError ? (
                          <p role="alert" className="text-xs text-destructive">
                            {renameError}
                          </p>
                        ) : null}
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            className="h-7 rounded-lg px-2 text-xs"
                            disabled={savingTitle}
                            onClick={cancelRename}
                          >
                            انصراف
                          </Button>
                          <Button
                            type="submit"
                            size="sm"
                            className="h-7 rounded-lg px-2.5 text-xs"
                            disabled={savingTitle}
                            aria-busy={savingTitle}
                          >
                            <Check className="size-3.5" aria-hidden="true" />
                            {savingTitle ? "در حال ثبت…" : "ذخیره نام"}
                          </Button>
                        </div>
                      </form>
                    ) : (
                      <div className="space-y-1.5 px-2.5 py-2">
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => handleSelectItem(item)}
                            disabled={isOpening || isDeleting}
                            className="group flex min-w-0 flex-1 flex-col gap-0.5 rounded-lg text-start focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                          >
                            <span className="flex items-center gap-1.5">
                              <span className="truncate text-[13px] leading-5 font-medium group-hover:text-primary">
                                {item.title}
                              </span>
                              {isOpening ? (
                                <Spinner active className="size-3.5 shrink-0" />
                              ) : null}
                            </span>
                            <span className="truncate text-[11px] leading-4 text-muted-foreground">
                              {formatUpdatedAt(item.updated_at)}
                            </span>
                          </button>

                          <DropdownMenu>
                            <DropdownMenuTrigger
                              render={
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="icon-sm"
                                  disabled={isDeleting || savingTitle}
                                  aria-label={`عملیات ${item.title}`}
                                  className="size-7 shrink-0 rounded-lg text-muted-foreground hover:text-foreground"
                                />
                              }
                            >
                              <MoreHorizontal
                                className="size-4"
                                aria-hidden="true"
                              />
                            </DropdownMenuTrigger>
                            <DropdownMenuContent
                              align="end"
                              sideOffset={6}
                              className="w-auto min-w-36"
                            >
                              <DropdownMenuItem
                                onClick={() => startRename(item)}
                              >
                                <Pencil aria-hidden="true" />
                                ویرایش نام
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                variant="destructive"
                                onClick={() => {
                                  setConfirmDeleteId(item.id)
                                  setPendingSwitchId(null)
                                }}
                              >
                                <Trash2 aria-hidden="true" />
                                حذف
                              </DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
                        </div>

                        {isPendingSwitch ? (
                          <div
                            role="alert"
                            className="flex flex-col gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2 text-xs"
                          >
                            <p className="leading-5">
                              گفتگوی فعلی ذخیره نشده است. با باز کردن این گفتگو،
                              پیام‌های فعلی بسته می‌شوند.
                            </p>
                            <div className="flex items-center justify-end gap-1.5">
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                className="h-7 text-xs"
                                onClick={() => setPendingSwitchId(null)}
                              >
                                انصراف
                              </Button>
                              <Button
                                type="button"
                                size="sm"
                                className="h-7 text-xs"
                                disabled={isOpening}
                                onClick={() => void openConversation(item.id)}
                              >
                                ادامه و باز کردن
                              </Button>
                            </div>
                          </div>
                        ) : null}

                        {isConfirmingDelete ? (
                          <div className="flex items-center justify-end gap-1 border-t border-border/50 pt-1.5">
                            <span className="me-auto text-[11px] text-destructive">
                              حذف شود؟
                            </span>
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              className="h-7 rounded-lg px-2 text-xs"
                              disabled={isDeleting}
                              onClick={() => setConfirmDeleteId(null)}
                            >
                              انصراف
                            </Button>
                            <Button
                              type="button"
                              variant="destructive"
                              size="sm"
                              className="h-7 rounded-lg px-2.5 text-xs"
                              disabled={isDeleting}
                              aria-busy={isDeleting}
                              onClick={() => void deleteConversation(item.id)}
                            >
                              {isDeleting ? "در حال حذف…" : "تأیید حذف"}
                            </Button>
                          </div>
                        ) : null}
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}
