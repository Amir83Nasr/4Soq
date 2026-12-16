/* Print-to-PDF helper: writes a standalone RTL document (with the app's
   IRANYekanX @font-face rules embedded as data URLs) into a window/iframe and
   opens the browser's print dialog, where the user saves it as an A4 PDF.
   Embedding the fonts removes any network/lazy-load race on mobile: the print
   snapshot always has the real Persian font and its ligatures. */

const URL_RE = /url\((["']?)([^)"']+)\1\)/g
const FONT_WEIGHTS = [300, 400, 500, 600, 700, 800]
const FONT_LOAD_TIMEOUT_MS = 4_000

const fontDataUrlCache = new Map<string, Promise<string>>()

async function fetchAsDataUrl(absoluteUrl: string): Promise<string> {
  const cached = fontDataUrlCache.get(absoluteUrl)
  if (cached) return cached
  const promise = (async () => {
    const response = await fetch(absoluteUrl)
    if (!response.ok) throw new Error(`font fetch failed: ${response.status}`)
    const blob = await response.blob()
    return await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.onerror = () => reject(new Error("font read failed"))
      reader.readAsDataURL(blob)
    })
  })()
  fontDataUrlCache.set(absoluteUrl, promise)
  promise.catch(() => fontDataUrlCache.delete(absoluteUrl))
  return promise
}

async function inlineFontUrls(
  cssText: string,
  baseHref: string
): Promise<string> {
  const matches = Array.from(cssText.matchAll(URL_RE))
  let result = cssText
  for (const match of matches) {
    const rawUrl = match[2]
    if (!rawUrl || rawUrl.startsWith("data:")) continue
    // CSSOM keeps font URLs relative to the stylesheet that declared them.
    const absoluteUrl = new URL(rawUrl, baseHref).href
    try {
      const dataUrl = await fetchAsDataUrl(absoluteUrl)
      result = result.replace(match[0], `url("${dataUrl}")`)
    } catch {
      // Keep the absolute URL so the document still loads the font if possible.
      result = result.replace(match[0], `url("${absoluteUrl}")`)
    }
  }
  return result
}

async function collectFontFaceCss(): Promise<string> {
  const rules: string[] = []
  for (const sheet of Array.from(document.styleSheets)) {
    let cssRules: CSSRuleList
    try {
      cssRules = sheet.cssRules
    } catch {
      // Cross-origin stylesheet — its font faces cannot be read here.
      continue
    }
    const baseHref = sheet.href ?? window.location.href
    for (const rule of Array.from(cssRules)) {
      if (rule.cssText.startsWith("@font-face")) {
        rules.push(await inlineFontUrls(rule.cssText, baseHref))
      }
    }
  }
  return rules.join("\n")
}

export async function buildPrintDocument({
  title,
  body,
  extraCss,
}: {
  title: string
  body: string
  extraCss: string
}): Promise<string> {
  const fontSans = getComputedStyle(document.documentElement)
    .getPropertyValue("--font-sans")
    .trim()
  const baseHref = `${window.location.origin}/`
  const fontFaceCss = await collectFontFaceCss()
  return `<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title}</title>
<base href="${baseHref}">
<style>
${fontFaceCss}
:root { --font-sans: ${fontSans}; }
${extraCss}
</style>
</head>
<body>${body}</body>
</html>`
}

function waitForFonts(win: Window): Promise<void> {
  const doc = win.document
  if (!doc.fonts) return Promise.resolve()
  const wait = (async () => {
    try {
      const raw = win
        .getComputedStyle(doc.documentElement)
        .getPropertyValue("--font-sans")
        .trim()
      const family = raw
        .split(",")[0]
        ?.trim()
        .replace(/^["']|["']$/g, "")
      const loads = family
        ? FONT_WEIGHTS.map((weight) =>
            doc.fonts.load(`${weight} 12pt "${family}"`)
          )
        : []
      await Promise.all([doc.fonts.ready, ...loads])
    } catch {
      // Font loading API unavailable or a face failed — print anyway.
    }
  })()
  const timeout = new Promise<void>((resolve) => {
    window.setTimeout(resolve, FONT_LOAD_TIMEOUT_MS)
  })
  return Promise.race([wait, timeout])
}

function printWindow(win: Window): void {
  win.focus()
  win.print()
}

async function renderIntoWindow(
  win: Window,
  htmlPromise: Promise<string>
): Promise<void> {
  const html = await htmlPromise
  if (win.closed) return
  win.document.open()
  win.document.write(html)
  win.document.close()
  win.addEventListener("afterprint", () => {
    win.close()
  })
  await waitForFonts(win)
  if (!win.closed) printWindow(win)
}

async function renderIntoIframe(htmlPromise: Promise<string>): Promise<void> {
  const frame = document.createElement("iframe")
  frame.setAttribute("aria-hidden", "true")
  frame.style.position = "fixed"
  frame.style.inset = "0"
  frame.style.width = "100%"
  frame.style.height = "100%"
  frame.style.border = "0"
  frame.style.opacity = "0"
  frame.style.pointerEvents = "none"
  frame.style.zIndex = "-1"
  document.body.appendChild(frame)
  const win = frame.contentWindow
  if (!win) {
    frame.remove()
    throw new Error("print frame unavailable")
  }
  try {
    const html = await htmlPromise
    win.document.open()
    win.document.write(html)
    win.document.close()
    win.addEventListener("afterprint", () => {
      frame.remove()
    })
    await waitForFonts(win)
    printWindow(win)
    // Browsers without afterprint on iframes still get the frame removed.
    window.setTimeout(() => frame.remove(), 60_000)
  } catch (error) {
    frame.remove()
    throw error
  }
}

/**
 * Opens the print dialog for the generated document (Save as PDF).
 * The popup is opened synchronously so mobile browsers keep the user-gesture
 * allowance while the fonts are prepared.
 */
export function printPdfDocument(html: Promise<string>): Promise<void> {
  const win = window.open("", "charsooq-pdf-print", "width=900,height=1100")
  if (win) {
    return renderIntoWindow(win, html).catch((error: unknown) => {
      win.close()
      throw error
    })
  }
  return renderIntoIframe(html)
}
