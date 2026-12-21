/* Standalone A4 RTL PDF builder for AI analysis markdown.
   Reuses `buildPrintDocument` from `print-pdf.ts`, which embeds the app's
   IRANYekanX @font-face rules as data URLs so Persian typography, ligatures,
   and layout stay identical even on devices where IRANYekanX is not installed. */

import {
  computeProportionalColumnWidths,
  parseInlineMarkdown,
  parseMarkdown,
  type InlineToken,
  type TableAlignment,
} from "./analysis-markdown"
import { sanitizeEnglishFileBase } from "./analysis-docx"
import { buildPrintDocument } from "./print-pdf"

export type AnalysisPdfOptions = {
  /** Main document title shown inside the report (e.g. "تحلیل گزارش خرید"). */
  title: string
  /** Optional subtitle shown below the title (e.g. saved history entry name). */
  subtitle?: string
  /** Optional pre-formatted Persian date/time label. */
  dateLabel?: string
  /** Markdown analysis content. */
  content: string
  /** ASCII English base filename used as the PDF document title. */
  fileName: string
}

const PDF_CSS = `
@page { size: A4 portrait; margin: 12mm 12mm 14mm; }
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  width: 100%;
  max-width: 100%;
  direction: rtl;
  text-align: right;
  background: #fff;
  color: #1f2937;
}
body {
  font-family: var(--font-sans), Tahoma, sans-serif;
  font-size: 9.5pt;
  line-height: 1.75;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
  font-variant-numeric: tabular-nums;
}
.report {
  width: 100%;
  max-width: 100%;
  margin: 0 auto;
  overflow-wrap: break-word;
}
@media screen {
  body { background: #ececec; padding: 20px 0; }
  .report {
    width: 210mm;
    max-width: 100%;
    min-height: 297mm;
    padding: 12mm 14mm 14mm;
    background: #fff;
    box-shadow: 0 2px 16px rgba(0, 0, 0, 0.14);
  }
}
@media print {
  html, body {
    width: 100%;
    max-width: 100%;
    margin: 0;
    padding: 0;
    overflow-x: hidden;
  }
  .report {
    width: 100%;
    max-width: 100%;
    margin: 0;
    /* Small symmetric inner gutter keeps borders, RTL list markers, and
       ligature overhangs safely inside the printable box across browsers. */
    padding: 0 2mm;
  }
}
.doc-head {
  width: 100%;
  max-width: 100%;
  padding-bottom: 4mm;
  margin-bottom: 5mm;
  border-bottom: 2px solid #1e3a5f;
}
.doc-title {
  margin: 0;
  padding: 0;
  border: 0;
  font-size: 16pt;
  font-weight: 800;
  line-height: 1.35;
  color: #1e3a5f;
}
.doc-subtitle {
  margin: 1mm 0 0;
  font-size: 10.5pt;
  font-weight: 700;
  color: #0f172a;
}
.doc-meta {
  margin: 1.5mm 0 0;
  font-size: 8.5pt;
  color: #64748b;
}
.content {
  width: 100%;
  max-width: 100%;
  overflow-wrap: break-word;
}
.content > :first-child { margin-top: 0; }
.content h1, .content h2, .content h3, .content h4 {
  margin: 5mm 0 2mm;
  line-height: 1.45;
  font-weight: 700;
  text-align: right;
  break-after: avoid;
  page-break-after: avoid;
}
.content h1 {
  font-size: 13.5pt;
  color: #1e3a5f;
  padding-bottom: 1.5mm;
  border-bottom: 1px solid #1e3a5f;
}
.content h2 { font-size: 12pt; color: #1e3a5f; }
.content h3 { font-size: 10.5pt; color: #0f172a; }
.content h4 { font-size: 9.8pt; color: #334155; }
p {
  margin: 0 0 2.6mm;
  text-align: right;
}
strong { font-weight: 700; color: #0f172a; }
em { font-style: italic; }
del { opacity: 0.72; }
a {
  color: #1d4ed8;
  text-decoration: underline;
  text-underline-offset: 2px;
  overflow-wrap: anywhere;
}
blockquote {
  max-width: 100%;
  margin: 3mm 0 3.5mm;
  padding: 2.5mm 3.5mm;
  border-inline-start: 3px solid #1e3a5f;
  background: #f8fafc;
  color: #334155;
  text-align: right;
  break-inside: avoid;
}
ul, ol {
  max-width: 100%;
  margin: 0 0 3mm;
  padding-inline-start: 6.5mm;
  padding-inline-end: 0;
  text-align: right;
}
ol {
  list-style-type: persian;
}
ul.task-list {
  list-style: none;
  padding-inline-start: 0;
}
li.task-item {
  list-style: none;
  display: flex;
  align-items: flex-start;
  gap: 2mm;
}
.task-box {
  flex-shrink: 0;
  width: 3.4mm;
  height: 3.4mm;
  margin-top: 1.1mm;
  border: 0.35mm solid #64748b;
  border-radius: 0.8mm;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 2.6mm;
  line-height: 1;
}
.task-box.checked {
  background: #1e3a5f;
  border-color: #1e3a5f;
  color: #fff;
}
.task-text.checked {
  color: #64748b;
  text-decoration: line-through;
}
li {
  margin: 0 0 1.4mm;
  line-height: 1.7;
  overflow-wrap: break-word;
}
code.inline-code {
  direction: ltr;
  unicode-bidi: isolate;
  display: inline;
  max-width: 100%;
  padding: 0 1.2mm;
  border-radius: 1mm;
  background: #f1f5f9;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 8.2pt;
  color: #0f172a;
  overflow-wrap: anywhere;
  box-decoration-break: clone;
  -webkit-box-decoration-break: clone;
}
pre.code-block {
  direction: ltr;
  text-align: left;
  max-width: 100%;
  margin: 3mm 0 3.5mm;
  padding: 2.8mm 3.2mm;
  border: 1px solid #cbd5e1;
  border-radius: 1.5mm;
  background: #f1f5f9;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 8pt;
  line-height: 1.55;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  color: #0f172a;
  break-inside: avoid;
}
hr {
  border: 0;
  border-top: 1px solid #e2e8f0;
  margin: 4mm 0;
}
.table-wrap {
  width: 100%;
  max-width: 100%;
  margin: 2.5mm 0 4mm;
}
table {
  width: 100%;
  max-width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
  font-size: 8.4pt;
  line-height: 1.55;
  direction: rtl;
}
table.cols-mid { font-size: 7.7pt; }
table.cols-wide { font-size: 7pt; line-height: 1.45; }
thead { display: table-header-group; }
tr { break-inside: avoid; page-break-inside: avoid; }
th, td {
  border: 1px solid #cbd5e1;
  padding: 1.7mm 1.8mm;
  vertical-align: middle;
  overflow-wrap: break-word;
  word-break: normal;
}
table.cols-wide th, table.cols-wide td { padding: 1.3mm 1.1mm; }
th {
  background: #eef2f6;
  color: #1e3a5f;
  font-weight: 700;
  border-bottom: 1.5px solid #1e3a5f;
}
tbody tr:nth-child(even) td { background: #f8fafc; }
.align-start { text-align: right; }
.align-center { text-align: center; }
.align-end { text-align: left; }
`

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;")
}

function sanitizeHttpUrl(raw: string): string | null {
  try {
    const parsed = new URL(raw)
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href
    }
    return null
  } catch {
    return null
  }
}

function alignClass(alignment: TableAlignment | undefined): string {
  if (alignment === "center") return "align-center"
  if (alignment === "end") return "align-end"
  return "align-start"
}

function renderTokensHtml(tokens: InlineToken[]): string {
  return tokens
    .map((token) => {
      switch (token.type) {
        case "text":
          return escapeHtml(token.value)
        case "br":
          return "<br>"
        case "boldItalic":
          return `<strong><em>${renderTokensHtml(token.children)}</em></strong>`
        case "bold":
          return `<strong>${renderTokensHtml(token.children)}</strong>`
        case "italic":
          return `<em>${renderTokensHtml(token.children)}</em>`
        case "strike":
          return `<del>${renderTokensHtml(token.children)}</del>`
        case "code":
          return `<code class="inline-code">${escapeHtml(token.value)}</code>`
        case "link": {
          const safeUrl = sanitizeHttpUrl(token.url)
          if (!safeUrl) return escapeHtml(token.text)
          return `<a href="${escapeHtml(safeUrl)}" target="_blank" rel="noreferrer noopener">${escapeHtml(token.text)}</a>`
        }
      }
    })
    .join("")
}

function renderInlineHtml(text: string): string {
  return renderTokensHtml(parseInlineMarkdown(text))
}

export function renderAnalysisPdfBodyHtml(options: {
  title: string
  subtitle?: string
  dateLabel?: string
  content: string
}): string {
  const blocks = parseMarkdown(options.content)
  const metaParts = ["چهارسوق"]
  if (options.dateLabel && options.dateLabel.trim() !== "") {
    metaParts.push(options.dateLabel.trim())
  }

  const headHtml =
    '<header class="doc-head">' +
    `<h1 class="doc-title">${escapeHtml(options.title)}</h1>` +
    (options.subtitle && options.subtitle.trim() !== ""
      ? `<p class="doc-subtitle">${escapeHtml(options.subtitle.trim())}</p>`
      : "") +
    `<p class="doc-meta">${escapeHtml(metaParts.join("  ·  "))}</p>` +
    "</header>"

  const bodyHtml = blocks
    .map((block) => {
      switch (block.type) {
        case "heading":
          return `<h${block.level}>${renderInlineHtml(block.text)}</h${block.level}>`
        case "paragraph":
          return `<p>${renderInlineHtml(block.text)}</p>`
        case "quote":
          return `<blockquote>${renderInlineHtml(block.text)}</blockquote>`
        case "code":
          return `<pre class="code-block"><code>${escapeHtml(block.lines.join("\n"))}</code></pre>`
        case "ul":
        case "ol": {
          const tag = block.type
          const allTasks =
            tag === "ul" &&
            block.items.length > 0 &&
            block.items.every((item) => item.checked !== undefined)
          const startAttr =
            block.type === "ol" && block.start && block.start !== 1
              ? ` start="${block.start}"`
              : ""
          const listClass = allTasks ? ' class="task-list"' : ""
          const items = block.items
            .map((item) => {
              const style =
                item.level > 0
                  ? ` style="margin-inline-start:${item.level * 5}mm"`
                  : ""
              if (item.checked !== undefined) {
                const boxClass = item.checked ? "task-box checked" : "task-box"
                const textClass = item.checked
                  ? "task-text checked"
                  : "task-text"
                const mark = item.checked ? "&#10003;" : ""
                return `<li class="task-item"${style}><span class="${boxClass}">${mark}</span><span class="${textClass}">${renderInlineHtml(item.text)}</span></li>`
              }
              return `<li${style}>${renderInlineHtml(item.text)}</li>`
            })
            .join("")
          return `<${tag}${startAttr}${listClass}>${items}</${tag}>`
        }
        case "table": {
          const colCount = block.header.length
          const tableClass =
            colCount >= 7
              ? ' class="cols-wide"'
              : colCount >= 5
                ? ' class="cols-mid"'
                : ""
          const colPercents = computeProportionalColumnWidths(
            block.header,
            block.rows,
            100
          )
          const colgroup = `<colgroup>${colPercents
            .map((pct) => `<col style="width:${pct.toFixed(2)}%">`)
            .join("")}</colgroup>`
          const thead = block.header
            .map(
              (cell, i) =>
                `<th class="${alignClass(block.alignments[i])}">${renderInlineHtml(cell)}</th>`
            )
            .join("")
          const tbody = block.rows
            .map(
              (row) =>
                `<tr>${row
                  .map(
                    (cell, i) =>
                      `<td class="${alignClass(block.alignments[i])}">${renderInlineHtml(cell)}</td>`
                  )
                  .join("")}</tr>`
            )
            .join("")
          return `<div class="table-wrap"><table${tableClass}>${colgroup}<thead><tr>${thead}</tr></thead><tbody>${tbody}</tbody></table></div>`
        }
        case "hr":
          return "<hr>"
      }
    })
    .join("")

  return `<article class="report">${headHtml}<div class="content">${bodyHtml}</div></article>`
}

export function buildAnalysisPdfDocument(
  options: AnalysisPdfOptions
): Promise<string> {
  return buildPrintDocument({
    // An ASCII English title makes the browser's Save-as-PDF default filename English.
    title: sanitizeEnglishFileBase(options.fileName),
    body: renderAnalysisPdfBodyHtml(options),
    extraCss: PDF_CSS,
  })
}
