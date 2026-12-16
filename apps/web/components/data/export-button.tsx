"use client"

import { useState } from "react"
import { Download } from "lucide-react"

import { cn } from "@workspace/ui/lib/utils"
import { Button } from "@workspace/ui/primitives/button"
import { Spinner } from "@workspace/ui/primitives/spinner"
import { toast } from "@workspace/ui/primitives/sonner"

import { ApiRequestError } from "@/lib/api"
import { downloadFile } from "@/lib/download"

/**
 * "خروجی گرفتن از اطلاعات" button: one click downloads the current table view.
 *
 * The URL is built lazily so the current filters and columns are read at click
 * time. The button stays busy until the file starts, and API errors (401
 * excepted) are reported via toast.
 */
export function ExportButton({
  buildUrl,
  onUnauthorized,
  label = "خروجی گرفتن از اطلاعات",
  compact = false,
}: {
  buildUrl: () => string
  onUnauthorized: () => void
  label?: string
  /** Icon-only trigger for tight rows (mobile search bar). */
  compact?: boolean
}) {
  const [busy, setBusy] = useState(false)

  async function run() {
    setBusy(true)
    try {
      await downloadFile(buildUrl(), "products.xlsx", {
        onUnauthorized,
      })
    } catch (err: unknown) {
      // 401 already navigated away; any other failure stays on this page.
      if (err instanceof ApiRequestError && err.status === 401) return
      toast.error(
        err instanceof ApiRequestError
          ? err.message
          : "دانلود خروجی ناموفق بود. دوباره تلاش کنید."
      )
    } finally {
      setBusy(false)
    }
  }

  if (compact) {
    return (
      <div className="relative shrink-0">
        <Button
          type="button"
          variant="outline"
          size="icon"
          aria-label={label}
          disabled={busy}
          onClick={() => void run()}
          className="size-11 shrink-0 rounded-2xl"
        >
          {busy ? (
            <Spinner active />
          ) : (
            <Download className="size-5" aria-hidden="true" />
          )}
        </Button>
      </div>
    )
  }

  return (
    <div className="flex w-full flex-col gap-2 sm:w-56 sm:shrink-0">
      <Button
        type="button"
        variant="outline"
        disabled={busy}
        onClick={() => void run()}
        className="h-11 w-full justify-center gap-2 rounded-2xl sm:h-9"
      >
        {/* Same icon box as the sync panels: the download glyph crossfades
            into a spinner without resizing, so the icon-to-label gap never
            changes and the label keeps its idle width. */}
        <span
          data-icon="inline-start"
          aria-hidden="true"
          className="relative inline-flex size-4 shrink-0"
        >
          <Download
            className={cn(
              "absolute inset-0 size-4 transition-opacity duration-200 ease-out motion-reduce:transition-none",
              busy ? "opacity-0" : "opacity-100"
            )}
          />
          <Spinner active={busy} className="absolute inset-0" />
        </span>
        <span>{label}</span>
      </Button>
      {/* Same two-line reserve as the sync panels, so the export button column
          matches their height and the row never shifts when a download starts. */}
      <div className="hidden min-h-8 w-full text-start text-xs leading-4 text-muted-foreground sm:block">
        {busy ? "در حال آماده‌سازی خروجی…" : "دریافت داده‌ها در قالب اکسل"}
      </div>
    </div>
  )
}
