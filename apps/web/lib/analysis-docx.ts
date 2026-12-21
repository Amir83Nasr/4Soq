/* Zero-dependency RTL A4 Word (.docx) generator for AI analysis markdown.
   Emits spec-compliant OOXML packaged in a UTF-8 STORE ZIP archive so
   Microsoft Word, LibreOffice Writer, Google Docs, and Apple Pages open the
   file cleanly without repair warnings.

   Key Persian/RTL choices:
   - Font: Tahoma (pre-installed on Windows, macOS, Microsoft Word, Google
     Docs, and LibreOffice with crisp Persian shaping) with Arial fallback
     via altName and Arabic/Persian charset (B2) in fontTable.xml.
   - Complex Script props (w:cs, w:szCs, w:bCs, w:iCs, w:rtl, fa-IR lang) are
     set on every Persian text run so Word applies font/size/weight properly.
   - Alignment: in Word [MS-OE376] with w:bidi enabled, w:jc="right" is
     mirrored to the LEFT margin. Use logical w:jc="start" so RTL text aligns
     to the visual RIGHT margin across Word, LibreOffice, Google Docs & Pages.
   - Page size: A4 portrait (210 × 297 mm = 11906 × 16838 twips) with
     balanced margins (14 mm sides, 16 mm top/bottom → 10318 twips printable).
   - Tables use w:bidiVisual, fixed layout, proportional column widths, repeat
     header row (w:tblHeader), cantSplit rows, and adaptive font sizing. */

import {
  computeProportionalColumnWidths,
  parseInlineMarkdown,
  parseMarkdown,
  type HeadingLevel,
  type InlineToken,
  type MarkdownBlock,
  type TableAlignment,
} from "./analysis-markdown"

const FONT_PERSIAN = "Tahoma"
const FONT_FALLBACK = "Arial"
const FONT_MONO = "Courier New"

// A4 portrait dimensions and margins in twips (1 mm ≈ 56.6929 twips).
const PAGE_WIDTH = 11906
const PAGE_HEIGHT = 16838
const MARGIN_TOP = 907 // 16 mm
const MARGIN_BOTTOM = 907 // 16 mm
const MARGIN_LEFT = 794 // 14 mm
const MARGIN_RIGHT = 794 // 14 mm
const MARGIN_HEADER = 454 // 8 mm
const MARGIN_FOOTER = 454 // 8 mm
const CONTENT_WIDTH = PAGE_WIDTH - MARGIN_LEFT - MARGIN_RIGHT // 10318 twips

const COLOR_ACCENT = "1E3A5F"
const COLOR_HEADING = "0F172A"
const COLOR_TEXT = "1F2937"
const COLOR_MUTED = "64748B"
const COLOR_LINK = "1D4ED8"
const COLOR_BORDER = "CBD5E1"
const COLOR_RULE_LIGHT = "E2E8F0"
const COLOR_TABLE_HEADER_BG = "EEF2F6"
const COLOR_TABLE_STRIPE_BG = "F8FAFC"
const COLOR_QUOTE_BG = "F8FAFC"
const COLOR_CODE_BG = "F1F5F9"

const DOCX_MIME =
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

const XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'

// Strips illegal XML 1.0 control characters (keeps tab 0x09, LF 0x0A, CR 0x0D).
function stripInvalidXmlChars(value: string): string {
  let out = ""
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i)
    const isAllowed =
      code === 0x09 ||
      code === 0x0a ||
      code === 0x0d ||
      (code >= 0x20 && code !== 0xfffe && code !== 0xffff)
    if (isAllowed) out += value[i]
  }
  return out
}

export type AnalysisDocxOptions = {
  /** Main document title (e.g. "تحلیل گزارش خرید"). */
  title: string
  /** Optional subtitle (e.g. saved history entry name). */
  subtitle?: string
  /** Optional pre-formatted Persian date/time label. */
  dateLabel?: string
  /** Markdown analysis content. */
  content: string
  /** Optional timestamp written into document metadata. */
  generatedAt?: Date | null
  /** Optional ASCII English base filename (without extension). */
  fileName?: string
}

function escapeXml(value: string): string {
  return stripInvalidXmlChars(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;")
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

function textElement(value: string): string {
  const cleaned = stripInvalidXmlChars(value)
  const needsPreserve =
    cleaned.startsWith(" ") ||
    cleaned.endsWith(" ") ||
    cleaned.includes("  ") ||
    cleaned.includes("\t")
  return `<w:t${needsPreserve ? ' xml:space="preserve"' : ""}>${escapeXml(cleaned)}</w:t>`
}

type RunStyle = {
  size?: number // half-points (e.g. 20 = 10pt)
  bold?: boolean
  italic?: boolean
  strike?: boolean
  underline?: boolean
  color?: string
  font?: string
  mono?: boolean
  shading?: string
  rtl?: boolean
}

function buildRunProps(style: RunStyle): string {
  const font = style.font ?? (style.mono ? FONT_MONO : FONT_PERSIAN)
  const size = style.size ?? 20
  const rtl = style.rtl ?? !style.mono
  const parts: string[] = [
    `<w:rFonts w:ascii="${escapeXml(font)}" w:hAnsi="${escapeXml(font)}" w:cs="${escapeXml(font)}" w:eastAsia="${escapeXml(font)}"/>`,
  ]
  if (style.bold) parts.push("<w:b/><w:bCs/>")
  if (style.italic) parts.push("<w:i/><w:iCs/>")
  if (style.strike) parts.push("<w:strike/>")
  if (style.color) parts.push(`<w:color w:val="${style.color}"/>`)
  parts.push(`<w:sz w:val="${size}"/><w:szCs w:val="${size}"/>`)
  if (style.underline) parts.push('<w:u w:val="single"/>')
  if (style.shading) {
    parts.push(
      `<w:shd w:val="clear" w:color="auto" w:fill="${style.shading}"/>`
    )
  }
  if (rtl) parts.push("<w:rtl/>")
  parts.push('<w:lang w:val="en-US" w:bidi="fa-IR"/>')
  return `<w:rPr>${parts.join("")}</w:rPr>`
}

function buildRun(text: string, style: RunStyle): string {
  if (text === "") return ""
  return `<w:r>${buildRunProps(style)}${textElement(text)}</w:r>`
}

type DocxContext = {
  hyperlinks: Array<{ id: string; url: string }>
  orderedListCount: number
  addHyperlink(url: string): string
  nextOrderedListId(): number
}

function createContext(): DocxContext {
  const hyperlinks: Array<{ id: string; url: string }> = []
  let orderedListCount = 0
  return {
    hyperlinks,
    get orderedListCount() {
      return orderedListCount
    },
    addHyperlink(url: string): string {
      // rId1..rId5 are reserved for styles, numbering, settings, fontTable, footer1.
      const id = `rId${6 + hyperlinks.length}`
      hyperlinks.push({ id, url })
      return id
    },
    nextOrderedListId(): number {
      orderedListCount += 1
      // numId=1 is reserved for unordered bullets; ordered lists start at 2.
      return 1 + orderedListCount
    },
  }
}

function renderInlineTokens(
  tokens: InlineToken[],
  baseStyle: RunStyle,
  ctx: DocxContext
): string {
  const out: string[] = []
  for (const token of tokens) {
    switch (token.type) {
      case "text":
        out.push(buildRun(token.value, baseStyle))
        break
      case "br":
        out.push("<w:r><w:br/></w:r>")
        break
      case "boldItalic":
        out.push(
          renderInlineTokens(
            token.children,
            { ...baseStyle, bold: true, italic: true },
            ctx
          )
        )
        break
      case "bold":
        out.push(
          renderInlineTokens(token.children, { ...baseStyle, bold: true }, ctx)
        )
        break
      case "italic":
        out.push(
          renderInlineTokens(
            token.children,
            { ...baseStyle, italic: true },
            ctx
          )
        )
        break
      case "strike":
        out.push(
          renderInlineTokens(
            token.children,
            { ...baseStyle, strike: true },
            ctx
          )
        )
        break
      case "code": {
        const codeSize = Math.max(14, (baseStyle.size ?? 20) - 2)
        out.push(
          buildRun(token.value, {
            ...baseStyle,
            mono: true,
            rtl: false,
            size: codeSize,
            shading: baseStyle.shading ?? COLOR_CODE_BG,
          })
        )
        break
      }
      case "link": {
        const safeUrl = sanitizeHttpUrl(token.url)
        if (!safeUrl) {
          out.push(buildRun(token.text, baseStyle))
          break
        }
        const relId = ctx.addHyperlink(safeUrl)
        const linkRun = buildRun(token.text, {
          ...baseStyle,
          color: COLOR_LINK,
          underline: true,
        })
        out.push(`<w:hyperlink r:id="${relId}">${linkRun}</w:hyperlink>`)
        break
      }
    }
  }
  return out.join("")
}

function renderInline(
  text: string,
  baseStyle: RunStyle,
  ctx: DocxContext
): string {
  return renderInlineTokens(parseInlineMarkdown(text), baseStyle, ctx)
}

// Logical values (start/end) align correctly with w:bidi in Word, LibreOffice,
// Google Docs, and Apple Pages: "start" resolves to visual RIGHT in RTL.
function mapTableJc(alignment: TableAlignment): "start" | "center" | "end" {
  if (alignment === "center") return "center"
  if (alignment === "end") return "end"
  return "start"
}

function computeColumnWidths(
  header: string[],
  rows: string[][],
  totalWidth: number
): number[] {
  const floats = computeProportionalColumnWidths(header, rows, totalWidth)
  if (floats.length === 0) return []
  const scaled = floats.map((w) => Math.floor(w))
  const remainder = totalWidth - scaled.reduce((acc, w) => acc + w, 0)
  if (remainder !== 0) {
    let widestIndex = 0
    for (let i = 1; i < scaled.length; i += 1) {
      if ((scaled[i] ?? 0) > (scaled[widestIndex] ?? 0)) widestIndex = i
    }
    scaled[widestIndex] = (scaled[widestIndex] ?? 0) + remainder
  }
  return scaled
}

function buildTableCell(
  text: string,
  width: number,
  options: {
    header: boolean
    striped: boolean
    alignment: TableAlignment
    fontSize: number
    padV: number
    padH: number
  },
  ctx: DocxContext
): string {
  const fill = options.header
    ? COLOR_TABLE_HEADER_BG
    : options.striped
      ? COLOR_TABLE_STRIPE_BG
      : undefined
  const bottomBorder = options.header
    ? `<w:bottom w:val="single" w:sz="10" w:space="0" w:color="${COLOR_ACCENT}"/>`
    : `<w:bottom w:val="single" w:sz="4" w:space="0" w:color="${COLOR_BORDER}"/>`

  const tcPrParts: string[] = [
    `<w:tcW w:w="${width}" w:type="dxa"/>`,
    `<w:tcBorders><w:top w:val="single" w:sz="4" w:space="0" w:color="${COLOR_BORDER}"/>${bottomBorder}<w:left w:val="single" w:sz="4" w:space="0" w:color="${COLOR_BORDER}"/><w:right w:val="single" w:sz="4" w:space="0" w:color="${COLOR_BORDER}"/></w:tcBorders>`,
  ]
  if (fill) {
    tcPrParts.push(`<w:shd w:val="clear" w:color="auto" w:fill="${fill}"/>`)
  }
  tcPrParts.push(
    `<w:tcMar><w:top w:w="${options.padV}" w:type="dxa"/><w:bottom w:w="${options.padV}" w:type="dxa"/><w:left w:w="${options.padH}" w:type="dxa"/><w:right w:w="${options.padH}" w:type="dxa"/></w:tcMar>`
  )
  tcPrParts.push('<w:vAlign w:val="center"/>')

  const jc = mapTableJc(options.alignment)
  // Strict ECMA-376 CT_PPrBase order: bidi → spacing → jc.
  const pPr = `<w:pPr><w:bidi/><w:spacing w:before="20" w:after="20" w:line="280" w:lineRule="auto"/><w:jc w:val="${jc}"/></w:pPr>`
  const runs = renderInline(
    text,
    {
      size: options.fontSize,
      bold: options.header,
      color: options.header ? COLOR_ACCENT : COLOR_TEXT,
    },
    ctx
  )

  return `<w:tc><w:tcPr>${tcPrParts.join("")}</w:tcPr><w:p>${pPr}${runs}</w:p></w:tc>`
}

function renderTableBlock(
  block: Extract<MarkdownBlock, { type: "table" }>,
  ctx: DocxContext
): string {
  const columnCount = block.header.length
  if (columnCount === 0) return ""
  const colWidths = computeColumnWidths(block.header, block.rows, CONTENT_WIDTH)
  // Scale font and cell padding gently so 7–8 column purchase/sale tables stay
  // crisp and readable inside A4 portrait width.
  const fontSize = columnCount >= 7 ? 15 : columnCount >= 5 ? 16 : 18
  const padV = columnCount >= 7 ? 65 : 85
  const padH = columnCount >= 7 ? 65 : 95

  const tblPr =
    "<w:tblPr>" +
    "<w:bidiVisual/>" +
    `<w:tblW w:w="${CONTENT_WIDTH}" w:type="dxa"/>` +
    "<w:tblBorders>" +
    `<w:top w:val="single" w:sz="6" w:space="0" w:color="${COLOR_ACCENT}"/>` +
    `<w:left w:val="single" w:sz="4" w:space="0" w:color="${COLOR_BORDER}"/>` +
    `<w:bottom w:val="single" w:sz="6" w:space="0" w:color="${COLOR_BORDER}"/>` +
    `<w:right w:val="single" w:sz="4" w:space="0" w:color="${COLOR_BORDER}"/>` +
    `<w:insideH w:val="single" w:sz="4" w:space="0" w:color="${COLOR_BORDER}"/>` +
    `<w:insideV w:val="single" w:sz="4" w:space="0" w:color="${COLOR_BORDER}"/>` +
    "</w:tblBorders>" +
    '<w:tblLayout w:type="fixed"/>' +
    `<w:tblCellMar><w:top w:w="${padV}" w:type="dxa"/><w:left w:w="${padH}" w:type="dxa"/><w:bottom w:w="${padV}" w:type="dxa"/><w:right w:w="${padH}" w:type="dxa"/></w:tblCellMar>` +
    '<w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="0" w:lastColumn="0" w:noHBand="0" w:noVBand="1"/>' +
    "</w:tblPr>"

  const tblGrid = `<w:tblGrid>${colWidths.map((w) => `<w:gridCol w:w="${w}"/>`).join("")}</w:tblGrid>`

  const headerCells = block.header
    .map((cell, i) =>
      buildTableCell(
        cell,
        colWidths[i] ?? 1000,
        {
          header: true,
          striped: false,
          alignment: block.alignments[i] ?? "start",
          fontSize,
          padV,
          padH,
        },
        ctx
      )
    )
    .join("")
  const headerRow = `<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>${headerCells}</w:tr>`

  const bodyRows = block.rows
    .map((row, rowIndex) => {
      const cells = row
        .map((cell, colIndex) =>
          buildTableCell(
            cell,
            colWidths[colIndex] ?? 1000,
            {
              header: false,
              striped: rowIndex % 2 === 1,
              alignment: block.alignments[colIndex] ?? "start",
              fontSize,
              padV,
              padH,
            },
            ctx
          )
        )
        .join("")
      return `<w:tr><w:trPr><w:cantSplit/></w:trPr>${cells}</w:tr>`
    })
    .join("")

  // Trailing spacer paragraph separates the table cleanly from the next block.
  const spacer =
    '<w:p><w:pPr><w:bidi/><w:spacing w:before="0" w:after="100" w:line="120" w:lineRule="auto"/></w:pPr></w:p>'

  return `<w:tbl>${tblPr}${tblGrid}${headerRow}${bodyRows}</w:tbl>${spacer}`
}

const HEADING_STYLE: Record<
  HeadingLevel,
  {
    size: number
    before: number
    after: number
    color: string
    border?: boolean
  }
> = {
  1: { size: 28, before: 240, after: 120, color: COLOR_ACCENT, border: true },
  2: { size: 24, before: 220, after: 90, color: COLOR_ACCENT },
  3: { size: 22, before: 180, after: 70, color: COLOR_HEADING },
  4: { size: 20, before: 140, after: 60, color: "334155" },
}

function renderHeading(
  block: Extract<MarkdownBlock, { type: "heading" }>,
  ctx: DocxContext
): string {
  const cfg = HEADING_STYLE[block.level]
  const pBdr = cfg.border
    ? `<w:pBdr><w:bottom w:val="single" w:sz="8" w:space="6" w:color="${COLOR_ACCENT}"/></w:pBdr>`
    : ""
  const pPr =
    "<w:pPr>" +
    `<w:pStyle w:val="Heading${block.level}"/>` +
    "<w:keepNext/>" +
    pBdr +
    "<w:bidi/>" +
    `<w:spacing w:before="${cfg.before}" w:after="${cfg.after}" w:line="320" w:lineRule="auto"/>` +
    '<w:jc w:val="start"/>' +
    "</w:pPr>"
  const runs = renderInline(
    block.text,
    { size: cfg.size, bold: true, color: cfg.color },
    ctx
  )
  return `<w:p>${pPr}${runs}</w:p>`
}

function renderParagraph(
  block: Extract<MarkdownBlock, { type: "paragraph" }>,
  ctx: DocxContext
): string {
  const pPr =
    '<w:pPr><w:bidi/><w:spacing w:before="0" w:after="110" w:line="340" w:lineRule="auto"/><w:jc w:val="start"/></w:pPr>'
  const runs = renderInline(block.text, { size: 19, color: COLOR_TEXT }, ctx)
  return `<w:p>${pPr}${runs}</w:p>`
}

function renderQuote(
  block: Extract<MarkdownBlock, { type: "quote" }>,
  ctx: DocxContext
): string {
  // In OOXML, w:pBdr left/right are physical edges, so w:right draws the RTL
  // accent bar on the reading-start edge.
  const pPr =
    "<w:pPr>" +
    `<w:pBdr><w:right w:val="single" w:sz="18" w:space="12" w:color="${COLOR_ACCENT}"/></w:pBdr>` +
    `<w:shd w:val="clear" w:color="auto" w:fill="${COLOR_QUOTE_BG}"/>` +
    "<w:bidi/>" +
    '<w:spacing w:before="80" w:after="120" w:line="330" w:lineRule="auto"/>' +
    '<w:ind w:left="160" w:right="160"/>' +
    '<w:jc w:val="start"/>' +
    "</w:pPr>"
  const runs = renderInline(
    block.text,
    { size: 18, italic: true, color: "334155" },
    ctx
  )
  return `<w:p>${pPr}${runs}</w:p>`
}

function renderCodeBlock(
  block: Extract<MarkdownBlock, { type: "code" }>
): string {
  const pPr =
    "<w:pPr>" +
    `<w:pBdr><w:top w:val="single" w:sz="4" w:space="6" w:color="${COLOR_BORDER}"/><w:left w:val="single" w:sz="4" w:space="8" w:color="${COLOR_BORDER}"/><w:bottom w:val="single" w:sz="4" w:space="6" w:color="${COLOR_BORDER}"/><w:right w:val="single" w:sz="4" w:space="8" w:color="${COLOR_BORDER}"/></w:pBdr>` +
    `<w:shd w:val="clear" w:color="auto" w:fill="${COLOR_CODE_BG}"/>` +
    '<w:bidi w:val="0"/>' +
    '<w:spacing w:before="80" w:after="120" w:line="260" w:lineRule="auto"/>' +
    '<w:jc w:val="left"/>' +
    "</w:pPr>"
  const runs = block.lines
    .map((line, i) => {
      const text = buildRun(line, {
        size: 16,
        mono: true,
        rtl: false,
        color: COLOR_HEADING,
        shading: COLOR_CODE_BG,
      })
      return i === 0 ? text : `<w:r><w:br/></w:r>${text}`
    })
    .join("")
  return `<w:p>${pPr}${runs}</w:p>`
}

function renderList(
  block: Extract<MarkdownBlock, { type: "ul" | "ol" }>,
  ctx: DocxContext
): string {
  const numId = block.type === "ul" ? 1 : ctx.nextOrderedListId()
  return block.items
    .map((item, idx) => {
      const isLast = idx === block.items.length - 1
      const level = Math.min(2, item.level)
      const pPr =
        "<w:pPr>" +
        `<w:numPr><w:ilvl w:val="${level}"/><w:numId w:val="${numId}"/></w:numPr>` +
        "<w:bidi/>" +
        `<w:spacing w:before="0" w:after="${isLast ? 110 : 55}" w:line="330" w:lineRule="auto"/>` +
        '<w:jc w:val="start"/>' +
        "</w:pPr>"
      const text =
        item.checked === undefined
          ? item.text
          : `${item.checked ? "☑" : "☐"} ${item.text}`
      const runs = renderInline(text, { size: 19, color: COLOR_TEXT }, ctx)
      return `<w:p>${pPr}${runs}</w:p>`
    })
    .join("")
}

function renderHr(): string {
  return (
    "<w:p><w:pPr>" +
    `<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="${COLOR_RULE_LIGHT}"/></w:pBdr>` +
    "<w:bidi/>" +
    '<w:spacing w:before="100" w:after="140"/>' +
    "</w:pPr></w:p>"
  )
}

function renderDocumentHeader(options: AnalysisDocxOptions): string {
  const parts: string[] = []
  parts.push(
    "<w:p><w:pPr>" +
      "<w:bidi/>" +
      '<w:spacing w:before="0" w:after="40" w:line="360" w:lineRule="auto"/>' +
      '<w:jc w:val="start"/>' +
      "</w:pPr>" +
      buildRun(options.title, { size: 32, bold: true, color: COLOR_ACCENT }) +
      "</w:p>"
  )

  if (options.subtitle && options.subtitle.trim() !== "") {
    parts.push(
      "<w:p><w:pPr>" +
        "<w:bidi/>" +
        '<w:spacing w:before="0" w:after="40" w:line="300" w:lineRule="auto"/>' +
        '<w:jc w:val="start"/>' +
        "</w:pPr>" +
        buildRun(options.subtitle.trim(), {
          size: 21,
          bold: true,
          color: COLOR_HEADING,
        }) +
        "</w:p>"
    )
  }

  const metaItems = ["چهارسوق"]
  if (options.dateLabel && options.dateLabel.trim() !== "") {
    metaItems.push(options.dateLabel.trim())
  }
  parts.push(
    "<w:p><w:pPr>" +
      `<w:pBdr><w:bottom w:val="single" w:sz="12" w:space="10" w:color="${COLOR_ACCENT}"/></w:pBdr>` +
      "<w:bidi/>" +
      '<w:spacing w:before="0" w:after="200" w:line="280" w:lineRule="auto"/>' +
      '<w:jc w:val="start"/>' +
      "</w:pPr>" +
      buildRun(metaItems.join("  ·  "), { size: 17, color: COLOR_MUTED }) +
      "</w:p>"
  )

  return parts.join("")
}

function buildDocumentXml(
  options: AnalysisDocxOptions,
  ctx: DocxContext
): string {
  const blocks = parseMarkdown(options.content)
  const bodyParts: string[] = [renderDocumentHeader(options)]

  for (const block of blocks) {
    switch (block.type) {
      case "heading":
        bodyParts.push(renderHeading(block, ctx))
        break
      case "paragraph":
        bodyParts.push(renderParagraph(block, ctx))
        break
      case "quote":
        bodyParts.push(renderQuote(block, ctx))
        break
      case "code":
        bodyParts.push(renderCodeBlock(block))
        break
      case "ul":
      case "ol":
        bodyParts.push(renderList(block, ctx))
        break
      case "table":
        bodyParts.push(renderTableBlock(block, ctx))
        break
      case "hr":
        bodyParts.push(renderHr())
        break
    }
  }

  const sectPr =
    "<w:sectPr>" +
    '<w:footerReference w:type="default" r:id="rId5"/>' +
    `<w:pgSz w:w="${PAGE_WIDTH}" w:h="${PAGE_HEIGHT}"/>` +
    `<w:pgMar w:top="${MARGIN_TOP}" w:right="${MARGIN_RIGHT}" w:bottom="${MARGIN_BOTTOM}" w:left="${MARGIN_LEFT}" w:header="${MARGIN_HEADER}" w:footer="${MARGIN_FOOTER}" w:gutter="0"/>` +
    '<w:cols w:space="720"/>' +
    "<w:bidi/>" +
    '<w:docGrid w:linePitch="360"/>' +
    "</w:sectPr>"

  return (
    `${XML_DECL}` +
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' +
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">' +
    `<w:body>${bodyParts.join("")}${sectPr}</w:body>` +
    "</w:document>"
  )
}

function buildStylesXml(): string {
  const headingDefs = ([1, 2, 3, 4] as const)
    .map((level) => {
      const cfg = HEADING_STYLE[level]
      return (
        `<w:style w:type="paragraph" w:styleId="Heading${level}">` +
        `<w:name w:val="heading ${level}"/>` +
        '<w:basedOn w:val="Normal"/>' +
        '<w:next w:val="Normal"/>' +
        '<w:pPr><w:keepNext/><w:bidi/><w:jc w:val="start"/></w:pPr>' +
        `<w:rPr><w:rFonts w:ascii="${FONT_PERSIAN}" w:hAnsi="${FONT_PERSIAN}" w:cs="${FONT_PERSIAN}" w:eastAsia="${FONT_PERSIAN}"/><w:b/><w:bCs/><w:color w:val="${cfg.color}"/><w:sz w:val="${cfg.size}"/><w:szCs w:val="${cfg.size}"/><w:rtl/><w:lang w:val="en-US" w:bidi="fa-IR"/></w:rPr>` +
        "</w:style>"
      )
    })
    .join("")

  return (
    `${XML_DECL}` +
    '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    "<w:docDefaults>" +
    "<w:rPrDefault><w:rPr>" +
    `<w:rFonts w:ascii="${FONT_PERSIAN}" w:hAnsi="${FONT_PERSIAN}" w:cs="${FONT_PERSIAN}" w:eastAsia="${FONT_PERSIAN}"/>` +
    `<w:color w:val="${COLOR_TEXT}"/>` +
    '<w:sz w:val="19"/><w:szCs w:val="19"/>' +
    '<w:lang w:val="en-US" w:bidi="fa-IR"/>' +
    "</w:rPr></w:rPrDefault>" +
    '<w:pPrDefault><w:pPr><w:bidi/><w:spacing w:after="100" w:line="320" w:lineRule="auto"/><w:jc w:val="start"/></w:pPr></w:pPrDefault>' +
    "</w:docDefaults>" +
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">' +
    '<w:name w:val="Normal"/>' +
    '<w:pPr><w:bidi/><w:jc w:val="start"/></w:pPr>' +
    "</w:style>" +
    headingDefs +
    "</w:styles>"
  )
}

function buildNumberingXml(orderedListCount: number): string {
  const bulletLevels = [
    { ilvl: 0, text: "•", left: 420, hanging: 240 },
    { ilvl: 1, text: "◦", left: 780, hanging: 240 },
    { ilvl: 2, text: "▪", left: 1140, hanging: 240 },
  ]
    .map(
      (lvl) =>
        `<w:lvl w:ilvl="${lvl.ilvl}">` +
        '<w:start w:val="1"/>' +
        '<w:numFmt w:val="bullet"/>' +
        `<w:lvlText w:val="${lvl.text}"/>` +
        '<w:lvlJc w:val="left"/>' +
        `<w:pPr><w:bidi/><w:ind w:left="${lvl.left}" w:hanging="${lvl.hanging}"/></w:pPr>` +
        `<w:rPr><w:rFonts w:ascii="${FONT_FALLBACK}" w:hAnsi="${FONT_FALLBACK}" w:cs="${FONT_FALLBACK}"/><w:color w:val="${COLOR_ACCENT}"/><w:sz w:val="19"/><w:szCs w:val="19"/></w:rPr>` +
        "</w:lvl>"
    )
    .join("")

  const decimalLevels = [
    { ilvl: 0, left: 440, hanging: 280 },
    { ilvl: 1, left: 800, hanging: 280 },
    { ilvl: 2, left: 1160, hanging: 280 },
  ]
    .map(
      (lvl) =>
        `<w:lvl w:ilvl="${lvl.ilvl}">` +
        '<w:start w:val="1"/>' +
        '<w:numFmt w:val="decimal"/>' +
        `<w:lvlText w:val="%${lvl.ilvl + 1}."/>` +
        '<w:lvlJc w:val="left"/>' +
        `<w:pPr><w:bidi/><w:ind w:left="${lvl.left}" w:hanging="${lvl.hanging}"/></w:pPr>` +
        `<w:rPr><w:rFonts w:ascii="${FONT_PERSIAN}" w:hAnsi="${FONT_PERSIAN}" w:cs="${FONT_PERSIAN}"/><w:b/><w:bCs/><w:color w:val="${COLOR_ACCENT}"/><w:sz w:val="18"/><w:szCs w:val="18"/><w:rtl/></w:rPr>` +
        "</w:lvl>"
    )
    .join("")

  const orderedNums = Array.from({ length: orderedListCount }, (_, idx) => {
    const numId = 2 + idx
    return (
      `<w:num w:numId="${numId}">` +
      '<w:abstractNumId w:val="1"/>' +
      '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>' +
      "</w:num>"
    )
  }).join("")

  return (
    `${XML_DECL}` +
    '<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    `<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>${bulletLevels}</w:abstractNum>` +
    `<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>${decimalLevels}</w:abstractNum>` +
    '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>' +
    orderedNums +
    "</w:numbering>"
  )
}

function buildSettingsXml(): string {
  return (
    `${XML_DECL}` +
    '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    '<w:defaultTabStop w:val="720"/>' +
    '<w:characterSpacingControl w:val="doNotCompress"/>' +
    '<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>' +
    '<w:themeFontLang w:val="en-US" w:bidi="fa-IR"/>' +
    "</w:settings>"
  )
}

function buildFontTableXml(): string {
  return (
    `${XML_DECL}` +
    '<w:fonts xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    `<w:font w:name="${FONT_PERSIAN}">` +
    `<w:altName w:val="${FONT_FALLBACK}"/>` +
    '<w:charset w:val="B2"/>' +
    '<w:family w:val="swiss"/>' +
    '<w:pitch w:val="variable"/>' +
    "</w:font>" +
    `<w:font w:name="${FONT_FALLBACK}">` +
    '<w:charset w:val="B2"/>' +
    '<w:family w:val="swiss"/>' +
    '<w:pitch w:val="variable"/>' +
    "</w:font>" +
    `<w:font w:name="${FONT_MONO}">` +
    '<w:charset w:val="00"/>' +
    '<w:family w:val="modern"/>' +
    '<w:pitch w:val="fixed"/>' +
    "</w:font>" +
    "</w:fonts>"
  )
}

function buildFooterXml(): string {
  const fieldStyle = buildRunProps({ size: 15, color: COLOR_MUTED })
  const field = (name: "PAGE" | "NUMPAGES"): string =>
    `<w:r>${fieldStyle}<w:fldChar w:fldCharType="begin"/></w:r>` +
    `<w:r>${fieldStyle}<w:instrText xml:space="preserve"> ${name} </w:instrText></w:r>` +
    `<w:r>${fieldStyle}<w:fldChar w:fldCharType="separate"/></w:r>` +
    `<w:r>${fieldStyle}<w:t>1</w:t></w:r>` +
    `<w:r>${fieldStyle}<w:fldChar w:fldCharType="end"/></w:r>`

  return (
    `${XML_DECL}` +
    '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    "<w:p><w:pPr>" +
    `<w:pBdr><w:top w:val="single" w:sz="4" w:space="6" w:color="${COLOR_RULE_LIGHT}"/></w:pBdr>` +
    "<w:bidi/>" +
    '<w:spacing w:before="60" w:after="0"/>' +
    '<w:jc w:val="center"/>' +
    "</w:pPr>" +
    buildRun("چهارسوق  ·  صفحه ", { size: 15, color: COLOR_MUTED }) +
    field("PAGE") +
    buildRun(" از ", { size: 15, color: COLOR_MUTED }) +
    field("NUMPAGES") +
    "</w:p>" +
    "</w:ftr>"
  )
}

function buildDocumentRelsXml(ctx: DocxContext): string {
  const hyperlinkRels = ctx.hyperlinks
    .map(
      (link) =>
        `<Relationship Id="${link.id}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="${escapeXml(link.url)}" TargetMode="External"/>`
    )
    .join("")

  return (
    `${XML_DECL}` +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' +
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>' +
    '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>' +
    '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable" Target="fontTable.xml"/>' +
    '<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>' +
    hyperlinkRels +
    "</Relationships>"
  )
}

function buildRootRelsXml(): string {
  return (
    `${XML_DECL}` +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>' +
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>' +
    '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>' +
    "</Relationships>"
  )
}

function buildContentTypesXml(): string {
  return (
    `${XML_DECL}` +
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
    '<Default Extension="xml" ContentType="application/xml"/>' +
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>' +
    '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>' +
    '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>' +
    '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>' +
    '<Override PartName="/word/fontTable.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml"/>' +
    '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>' +
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>' +
    '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>' +
    "</Types>"
  )
}

function buildCorePropsXml(options: AnalysisDocxOptions, now: Date): string {
  const iso = now.toISOString()
  const title = options.subtitle
    ? `${options.title} - ${options.subtitle}`
    : options.title
  return (
    `${XML_DECL}` +
    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" ' +
    'xmlns:dc="http://purl.org/dc/elements/1.1/" ' +
    'xmlns:dcterms="http://purl.org/dc/terms/" ' +
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">' +
    `<dc:title>${escapeXml(title)}</dc:title>` +
    "<dc:creator>چهارسوق</dc:creator>" +
    "<cp:lastModifiedBy>چهارسوق</cp:lastModifiedBy>" +
    `<dcterms:created xsi:type="dcterms:W3CDTF">${iso}</dcterms:created>` +
    `<dcterms:modified xsi:type="dcterms:W3CDTF">${iso}</dcterms:modified>` +
    "</cp:coreProperties>"
  )
}

function buildAppPropsXml(): string {
  return (
    `${XML_DECL}` +
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">' +
    "<Application>چهارسوق</Application>" +
    "</Properties>"
  )
}

// ---------------------------------------------------------------------------
// Minimal CRC-32 + STORE (method 0) ZIP writer with UTF-8 filename flag.
// ---------------------------------------------------------------------------

const CRC32_TABLE = (() => {
  const table = new Uint32Array(256)
  for (let i = 0; i < 256; i += 1) {
    let c = i
    for (let j = 0; j < 8; j += 1) {
      c = (c & 1) !== 0 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    }
    table[i] = c >>> 0
  }
  return table
})()

function crc32(data: Uint8Array): number {
  let crc = 0xffffffff
  for (let i = 0; i < data.length; i += 1) {
    const byte = data[i] ?? 0
    crc = (CRC32_TABLE[(crc ^ byte) & 0xff] ?? 0) ^ (crc >>> 8)
  }
  return (crc ^ 0xffffffff) >>> 0
}

function dosDateTime(date: Date): { time: number; dosDate: number } {
  const year = Math.max(1980, date.getFullYear())
  const month = date.getMonth() + 1
  const day = date.getDate()
  const hours = date.getHours()
  const minutes = date.getMinutes()
  const seconds = Math.floor(date.getSeconds() / 2)
  return {
    time: (hours << 11) | (minutes << 5) | seconds,
    dosDate: ((year - 1980) << 9) | (month << 5) | day,
  }
}

function buildZip(
  entries: Array<{ name: string; content: string }>,
  now: Date
): Uint8Array {
  const encoder = new TextEncoder()
  const { time, dosDate } = dosDateTime(now)
  const localParts: Uint8Array[] = []
  const centralParts: Uint8Array[] = []
  let offset = 0

  for (const entry of entries) {
    const nameBytes = encoder.encode(entry.name)
    const dataBytes = encoder.encode(entry.content)
    const checksum = crc32(dataBytes)

    // Local file header (30 bytes + filename)
    const localHeader = new Uint8Array(30 + nameBytes.length)
    const ldv = new DataView(localHeader.buffer)
    ldv.setUint32(0, 0x04034b50, true)
    ldv.setUint16(4, 20, true) // version needed
    ldv.setUint16(6, 0x0800, true) // UTF-8 flag
    ldv.setUint16(8, 0, true) // STORE
    ldv.setUint16(10, time, true)
    ldv.setUint16(12, dosDate, true)
    ldv.setUint32(14, checksum, true)
    ldv.setUint32(18, dataBytes.length, true)
    ldv.setUint32(22, dataBytes.length, true)
    ldv.setUint16(26, nameBytes.length, true)
    ldv.setUint16(28, 0, true) // extra length
    localHeader.set(nameBytes, 30)

    localParts.push(localHeader, dataBytes)

    // Central directory header (46 bytes + filename)
    const centralHeader = new Uint8Array(46 + nameBytes.length)
    const cdv = new DataView(centralHeader.buffer)
    cdv.setUint32(0, 0x02014b50, true)
    cdv.setUint16(4, 20, true) // version made by
    cdv.setUint16(6, 20, true) // version needed
    cdv.setUint16(8, 0x0800, true) // UTF-8 flag
    cdv.setUint16(10, 0, true) // STORE
    cdv.setUint16(12, time, true)
    cdv.setUint16(14, dosDate, true)
    cdv.setUint32(16, checksum, true)
    cdv.setUint32(20, dataBytes.length, true)
    cdv.setUint32(24, dataBytes.length, true)
    cdv.setUint16(28, nameBytes.length, true)
    cdv.setUint16(30, 0, true) // extra length
    cdv.setUint16(32, 0, true) // comment length
    cdv.setUint16(34, 0, true) // disk number
    cdv.setUint16(36, 0, true) // internal attrs
    cdv.setUint32(38, 0, true) // external attrs
    cdv.setUint32(42, offset, true) // relative offset
    centralHeader.set(nameBytes, 46)

    centralParts.push(centralHeader)
    offset += localHeader.length + dataBytes.length
  }

  const centralSize = centralParts.reduce((sum, part) => sum + part.length, 0)
  const eocd = new Uint8Array(22)
  const edv = new DataView(eocd.buffer)
  edv.setUint32(0, 0x06054b50, true)
  edv.setUint16(4, 0, true)
  edv.setUint16(6, 0, true)
  edv.setUint16(8, entries.length, true)
  edv.setUint16(10, entries.length, true)
  edv.setUint32(12, centralSize, true)
  edv.setUint32(16, offset, true)
  edv.setUint16(20, 0, true)

  const totalSize = offset + centralSize + eocd.length
  const output = new Uint8Array(totalSize)
  let cursor = 0
  for (const part of localParts) {
    output.set(part, cursor)
    cursor += part.length
  }
  for (const part of centralParts) {
    output.set(part, cursor)
    cursor += part.length
  }
  output.set(eocd, cursor)
  return output
}

export function buildAnalysisDocx(options: AnalysisDocxOptions): Uint8Array {
  const now = options.generatedAt ?? new Date()
  const ctx = createContext()
  const documentXml = buildDocumentXml(options, ctx)

  const entries: Array<{ name: string; content: string }> = [
    { name: "[Content_Types].xml", content: buildContentTypesXml() },
    { name: "_rels/.rels", content: buildRootRelsXml() },
    { name: "docProps/core.xml", content: buildCorePropsXml(options, now) },
    { name: "docProps/app.xml", content: buildAppPropsXml() },
    { name: "word/document.xml", content: documentXml },
    {
      name: "word/_rels/document.xml.rels",
      content: buildDocumentRelsXml(ctx),
    },
    { name: "word/styles.xml", content: buildStylesXml() },
    {
      name: "word/numbering.xml",
      content: buildNumberingXml(ctx.orderedListCount),
    },
    { name: "word/settings.xml", content: buildSettingsXml() },
    { name: "word/fontTable.xml", content: buildFontTableXml() },
    { name: "word/footer1.xml", content: buildFooterXml() },
  ]

  return buildZip(entries, now)
}

export function sanitizeEnglishFileBase(value: string): string {
  const cleaned = value
    .toLowerCase()
    .replace(/[^a-z0-9-]+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 80)
  return cleaned || "analysis-report"
}

export function buildAnalysisExportBaseName(
  scope: "dashboard" | "report:sale" | "report:purchase",
  generatedAt?: Date | null,
  historyId?: number | null
): string {
  const prefix =
    scope === "dashboard"
      ? "dashboard-analysis"
      : scope === "report:sale"
        ? "sale-report-analysis"
        : "purchase-report-analysis"
  const parts = [prefix]
  if (generatedAt && !Number.isNaN(generatedAt.getTime())) {
    const year = generatedAt.getFullYear()
    const month = String(generatedAt.getMonth() + 1).padStart(2, "0")
    const day = String(generatedAt.getDate()).padStart(2, "0")
    parts.push(`${year}-${month}-${day}`)
  }
  if (historyId !== null && historyId !== undefined) {
    parts.push(`history-${historyId}`)
  }
  return parts.join("-")
}

export function buildAnalysisDocxFilename(
  fileName?: string,
  generatedAt?: Date | null
): string {
  if (fileName && fileName.trim() !== "") {
    return `${sanitizeEnglishFileBase(fileName)}.docx`
  }
  const datePart =
    generatedAt && !Number.isNaN(generatedAt.getTime())
      ? `-${generatedAt.getFullYear()}-${String(generatedAt.getMonth() + 1).padStart(2, "0")}-${String(generatedAt.getDate()).padStart(2, "0")}`
      : ""
  return `analysis-report${datePart}.docx`
}

export function downloadAnalysisDocx(options: AnalysisDocxOptions): void {
  const bytes = buildAnalysisDocx(options)
  // Copy into a fresh ArrayBuffer so Blob receives a strict ArrayBuffer (not ArrayBufferLike).
  const buffer = bytes.buffer.slice(
    bytes.byteOffset,
    bytes.byteOffset + bytes.byteLength
  ) as ArrayBuffer
  const blob = new Blob([buffer], { type: DOCX_MIME })
  const objectUrl = URL.createObjectURL(blob)
  const anchor = document.createElement("a")
  anchor.href = objectUrl
  anchor.download = buildAnalysisDocxFilename(
    options.fileName,
    options.generatedAt
  )
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  // Safari needs the URL alive until the download starts.
  setTimeout(() => URL.revokeObjectURL(objectUrl), 0)
}
