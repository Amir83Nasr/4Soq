"use client"

import { useEffect, useRef, useState } from "react"
import { Check, Copy } from "lucide-react"

import { Button } from "@workspace/ui/primitives/button"
import { toast } from "@workspace/ui/primitives/sonner"
import { cn } from "@workspace/ui/lib/utils"

import { copyTextToClipboard } from "@/lib/clipboard"

const FEEDBACK_DURATION_MS = 3000

/**
 * Shared copy action with transient feedback: the button switches to a success
 * style, swaps its icon for a check, and shows the copied label for a couple of
 * seconds before returning to its idle state.
 */
export function CopyButton({
  text,
  label = "کپی",
  copiedLabel = "کپی شد",
  successMessage,
  errorMessage = "کپی انجام نشد.",
  variant = "outline",
  className,
  disabled,
}: {
  text: string
  label?: string
  copiedLabel?: string
  successMessage?: string
  errorMessage?: string
  variant?:
    | "default"
    | "outline"
    | "ghost"
    | "secondary"
    | "destructive"
    | "link"
  className?: string
  disabled?: boolean
}) {
  const [copied, setCopied] = useState(false)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) clearTimeout(timerRef.current)
    }
  }, [])

  async function handleCopy() {
    try {
      await copyTextToClipboard(text)
    } catch {
      toast.error(errorMessage)
      return
    }
    if (successMessage) toast.success(successMessage)
    setCopied(true)
    if (timerRef.current !== null) clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => setCopied(false), FEEDBACK_DURATION_MS)
  }

  return (
    <Button
      type="button"
      variant={variant}
      onClick={() => void handleCopy()}
      disabled={disabled}
      data-copied={copied ? "true" : undefined}
      className={cn(
        "transition-[color,background-color,border-color,box-shadow,transform] duration-200",
        "data-[copied=true]:scale-[1.03] data-[copied=true]:border-emerald-500/50 data-[copied=true]:bg-emerald-500/12 data-[copied=true]:text-emerald-700 dark:data-[copied=true]:border-emerald-400/40 dark:data-[copied=true]:bg-emerald-400/15 dark:data-[copied=true]:text-emerald-300",
        className
      )}
    >
      {copied ? (
        <Check
          key="check"
          className="size-3.5 animate-in duration-200 zoom-in-50 motion-reduce:animate-none"
          aria-hidden="true"
        />
      ) : (
        <Copy
          key="copy"
          className="size-3.5 animate-in duration-200 zoom-in-50 motion-reduce:animate-none"
          aria-hidden="true"
        />
      )}
      <span className="grid">
        <span
          className={cn(
            "col-start-1 row-start-1 transition-opacity duration-150",
            copied ? "opacity-0" : "opacity-100"
          )}
        >
          {label}
        </span>
        <span
          className={cn(
            "col-start-1 row-start-1 transition-opacity duration-150",
            copied ? "opacity-100" : "opacity-0"
          )}
        >
          {copiedLabel}
        </span>
      </span>
    </Button>
  )
}
