"use client"

import { useEffect, useState, type FormEvent } from "react"
import { Save } from "lucide-react"

import { Button } from "@workspace/ui/primitives/button"
import { Input } from "@workspace/ui/primitives/input"
import {
  ResponsiveDialog,
  ResponsiveDialogContent,
  ResponsiveDialogDescription,
  ResponsiveDialogFooter,
  ResponsiveDialogHeader,
  ResponsiveDialogTitle,
} from "@workspace/ui/primitives/responsive-dialog"
import { toast } from "@workspace/ui/primitives/sonner"

import { api, ApiRequestError, type AssistantConversation } from "@/lib/api"
import {
  getSavableAssistantMessages,
  suggestAssistantConversationTitle,
  type AssistantChatItem,
} from "@/lib/assistant-chat-store"

const MAX_TITLE_LENGTH = 200
const SAVE_ERROR = "ذخیره گفتگو انجام نشد؛ دوباره تلاش کنید."

interface AssistantSaveDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  messages: AssistantChatItem[]
  onSaved: (conversation: AssistantConversation) => void
}

export function AssistantSaveDialog({
  open,
  onOpenChange,
  messages,
  onSaved,
}: AssistantSaveDialogProps) {
  const [title, setTitle] = useState("")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!open) return
    setTitle(suggestAssistantConversationTitle(messages))
    setError(null)
  }, [open, messages])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving) return

    const savable = getSavableAssistantMessages(messages)
    if (savable.length === 0) {
      setError("پیام قابل ذخیره‌ای در این گفتگو وجود ندارد.")
      return
    }

    const trimmed = title.trim()
    if (!trimmed) {
      setError("عنوان گفتگو نمی‌تواند خالی باشد.")
      return
    }

    setSaving(true)
    setError(null)
    try {
      const saved = await api.saveAssistantConversation({
        title: trimmed,
        messages: savable,
      })
      setSaving(false)
      onSaved(saved)
      onOpenChange(false)
      toast.success(`گفتگوی «${saved.title}» در تاریخچه ذخیره شد.`)
    } catch (err) {
      setSaving(false)
      setError(err instanceof ApiRequestError ? err.message : SAVE_ERROR)
    }
  }

  return (
    <ResponsiveDialog open={open} onOpenChange={onOpenChange}>
      <ResponsiveDialogContent className="sm:max-w-md">
        <ResponsiveDialogHeader>
          <ResponsiveDialogTitle>ذخیره گفتگو</ResponsiveDialogTitle>
          <ResponsiveDialogDescription>
            یک نام برای این گفتگو انتخاب کنید تا هر زمان خواستید از بخش تاریخچه
            آن را دوباره باز کنید و ادامه دهید.
          </ResponsiveDialogDescription>
        </ResponsiveDialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4 px-4 sm:px-0">
          <div className="space-y-2">
            <label
              htmlFor="assistant-save-title"
              className="block text-sm font-medium"
            >
              نام گفتگو
            </label>
            <Input
              id="assistant-save-title"
              value={title}
              onChange={(event) => {
                setTitle(event.target.value)
                if (error) setError(null)
              }}
              maxLength={MAX_TITLE_LENGTH}
              disabled={saving}
              aria-invalid={error !== null}
              placeholder="مثلاً بررسی فروش هفته گذشته"
              autoFocus
            />
            {error ? (
              <p role="alert" className="text-xs text-destructive">
                {error}
              </p>
            ) : null}
          </div>
          <ResponsiveDialogFooter className="px-0 pb-4 sm:pb-0">
            <Button
              type="button"
              variant="outline"
              disabled={saving}
              onClick={() => onOpenChange(false)}
            >
              انصراف
            </Button>
            <Button type="submit" disabled={saving} aria-busy={saving}>
              <Save className="size-4" aria-hidden="true" />
              {saving ? "در حال ذخیره…" : "ذخیره در تاریخچه"}
            </Button>
          </ResponsiveDialogFooter>
        </form>
      </ResponsiveDialogContent>
    </ResponsiveDialog>
  )
}
