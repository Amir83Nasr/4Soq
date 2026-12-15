/* Clipboard helper with a fallback for non-secure contexts.

   `navigator.clipboard` is unavailable on plain HTTP and can reject when the
   browser denies write permission or the document is unfocused. The legacy
   selection + execCommand path still works there and on older Safari. */

function copyWithTextarea(text: string): boolean {
  const previousFocus =
    document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null
  // Inside a modal (Radix Dialog) the focus trap pulls focus back into the
  // dialog; mounting the hidden field inside it avoids breaking the selection.
  const container =
    previousFocus?.closest<HTMLElement>('[role="dialog"]') ?? document.body

  const textarea = document.createElement("textarea")
  textarea.value = text
  textarea.setAttribute("readonly", "")
  textarea.setAttribute("aria-hidden", "true")
  textarea.style.position = "fixed"
  textarea.style.insetBlockStart = "0"
  textarea.style.insetInlineStart = "-9999px"
  textarea.style.margin = "0"
  textarea.style.border = "0"
  textarea.style.padding = "0"
  textarea.style.opacity = "0"
  textarea.style.pointerEvents = "none"
  textarea.style.fontSize = "16px"
  container.appendChild(textarea)

  let copied = false
  try {
    textarea.focus({ preventScroll: true })
    textarea.select()
    textarea.setSelectionRange(0, text.length)
    copied = document.execCommand("copy")
  } catch {
    copied = false
  } finally {
    textarea.remove()
    previousFocus?.focus({ preventScroll: true })
  }
  return copied
}

export async function copyTextToClipboard(text: string): Promise<void> {
  if (
    typeof navigator !== "undefined" &&
    navigator.clipboard !== undefined &&
    window.isSecureContext
  ) {
    try {
      await navigator.clipboard.writeText(text)
      return
    } catch {
      // Permission denial or unfocused document — try the legacy path.
    }
  }
  if (!copyWithTextarea(text)) {
    throw new Error("Clipboard copy failed")
  }
}
