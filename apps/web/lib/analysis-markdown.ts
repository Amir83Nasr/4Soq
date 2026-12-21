export type HeadingLevel = 1 | 2 | 3 | 4

export type TableAlignment = "start" | "center" | "end"

export type ListItem = {
  text: string
  level: number
  checked?: boolean
}

export type MarkdownBlock =
  | { type: "heading"; level: HeadingLevel; text: string }
  | { type: "paragraph"; text: string }
  | { type: "quote"; text: string }
  | { type: "code"; lines: string[] }
  | { type: "ul"; items: ListItem[] }
  | { type: "ol"; start?: number; items: ListItem[] }
  | {
      type: "table"
      header: string[]
      alignments: TableAlignment[]
      rows: string[][]
    }
  | { type: "hr" }

export type InlineToken =
  | { type: "text"; value: string }
  | { type: "bold"; children: InlineToken[] }
  | { type: "italic"; children: InlineToken[] }
  | { type: "boldItalic"; children: InlineToken[] }
  | { type: "strike"; children: InlineToken[] }
  | { type: "code"; value: string }
  | { type: "link"; text: string; url: string }
  | { type: "br" }

const HEADING_PATTERN = /^\s{0,3}(#{1,6})\s+(.*)$/
const HR_PATTERN = /^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/
const QUOTE_PATTERN = /^\s*>\s?(.*)$/
const UL_PATTERN = /^(\s*)[-*+]\s+(.*)$/
const OL_PATTERN = /^(\s*)([0-9۰-۹]+)[.)]\s+(.*)$/
const TASK_PATTERN = /^\[([ xX✓✔]?)\]\s+(.*)$/
const FENCE_PATTERN = /^\s*```/
const TABLE_SEPARATOR_PATTERN =
  /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/

const INLINE_PATTERN_SOURCE =
  /\\([\\`*_{}[\]()#+\-.!~|])|<br\s*\/?>|\[([^\]]+)\]\(((?:https?:\/\/|\/(?!\/))[^\s)]*)\)|\*\*\*([^*\n]+)\*\*\*|___([^_\n]+)___|\*\*([^*]+)\*\*|__([^_]+)__|~~([^~\n]+)~~|\*([^*\n]+)\*|_([^_\n]+)_|`([^`]+)`/i

function isTableRow(line: string): boolean {
  return line.includes("|")
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "")
  const cells: string[] = []
  let current = ""
  for (let i = 0; i < trimmed.length; i += 1) {
    const ch = trimmed[i]
    if (ch === "\\" && trimmed[i + 1] === "|") {
      current += "|"
      i += 1
      continue
    }
    if (ch === "|") {
      cells.push(current.trim())
      current = ""
      continue
    }
    current += ch
  }
  cells.push(current.trim())
  return cells
}

function parseTableAlignments(
  separatorLine: string,
  columnCount: number
): TableAlignment[] {
  const raw = splitTableRow(separatorLine)
  const alignments: TableAlignment[] = []
  for (let i = 0; i < columnCount; i += 1) {
    const cell = raw[i] ?? ""
    const startsColon = cell.startsWith(":")
    const endsColon = cell.endsWith(":")
    if (startsColon && endsColon) alignments.push("center")
    else if (endsColon) alignments.push("end")
    else alignments.push("start")
  }
  return alignments
}

function indentLevel(whitespace: string): number {
  let width = 0
  for (const ch of whitespace) {
    width += ch === "\t" ? 2 : 1
  }
  return Math.min(3, Math.floor(width / 2))
}

function parseDigitNumber(raw: string): number {
  const ascii = raw.replace(/[۰-۹]/g, (digit) =>
    String(digit.charCodeAt(0) - 0x06f0)
  )
  const parsed = Number.parseInt(ascii, 10)
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 1
}

function startsBlock(line: string): boolean {
  return (
    HEADING_PATTERN.test(line) ||
    HR_PATTERN.test(line) ||
    QUOTE_PATTERN.test(line) ||
    UL_PATTERN.test(line) ||
    OL_PATTERN.test(line) ||
    FENCE_PATTERN.test(line)
  )
}

export function parseMarkdown(source: string): MarkdownBlock[] {
  const lines = source.replace(/\r\n?/g, "\n").split("\n")
  const blocks: MarkdownBlock[] = []
  let index = 0

  while (index < lines.length) {
    const line = lines[index] ?? ""
    if (line.trim() === "") {
      index += 1
      continue
    }

    if (FENCE_PATTERN.test(line)) {
      index += 1
      const codeLines: string[] = []
      while (index < lines.length && !FENCE_PATTERN.test(lines[index] ?? "")) {
        codeLines.push(lines[index] ?? "")
        index += 1
      }
      if (index < lines.length) index += 1
      blocks.push({ type: "code", lines: codeLines })
      continue
    }

    const heading = HEADING_PATTERN.exec(line)
    if (heading) {
      const level = Math.min(
        4,
        Math.max(1, heading[1]?.length ?? 1)
      ) as HeadingLevel
      blocks.push({
        type: "heading",
        level,
        text: (heading[2] ?? "").replace(/\s+#+\s*$/, "").trim(),
      })
      index += 1
      continue
    }

    if (HR_PATTERN.test(line)) {
      blocks.push({ type: "hr" })
      index += 1
      continue
    }

    if (QUOTE_PATTERN.test(line)) {
      const quoteLines: string[] = []
      while (index < lines.length) {
        const match = QUOTE_PATTERN.exec(lines[index] ?? "")
        if (!match) break
        quoteLines.push(match[1] ?? "")
        index += 1
      }
      blocks.push({ type: "quote", text: quoteLines.join(" ") })
      continue
    }

    if (UL_PATTERN.test(line)) {
      const items: ListItem[] = []
      while (index < lines.length) {
        const match = UL_PATTERN.exec(lines[index] ?? "")
        if (!match) break
        const rawText = match[2] ?? ""
        const taskMatch = TASK_PATTERN.exec(rawText)
        if (taskMatch) {
          const marker = taskMatch[1] ?? ""
          items.push({
            level: indentLevel(match[1] ?? ""),
            text: taskMatch[2] ?? "",
            checked: marker !== "" && marker !== " ",
          })
        } else {
          items.push({
            level: indentLevel(match[1] ?? ""),
            text: rawText,
          })
        }
        index += 1
      }
      blocks.push({ type: "ul", items })
      continue
    }

    if (OL_PATTERN.test(line)) {
      const items: ListItem[] = []
      const firstMatch = OL_PATTERN.exec(line)
      const explicitStart = parseDigitNumber(firstMatch?.[2] ?? "1")
      while (index < lines.length) {
        const match = OL_PATTERN.exec(lines[index] ?? "")
        if (!match) break
        items.push({
          level: indentLevel(match[1] ?? ""),
          text: match[3] ?? "",
        })
        index += 1
      }
      // Continue numbering when an ordered list resumes after nested bullets
      // (or right after a previous ordered block) with lazy "1." markers.
      let start = explicitStart
      if (explicitStart === 1) {
        const prev = blocks[blocks.length - 1]
        const beforePrev = blocks[blocks.length - 2]
        if (prev?.type === "ol") {
          start = (prev.start ?? 1) + prev.items.length
        } else if (prev?.type === "ul" && beforePrev?.type === "ol") {
          const lastOlText =
            beforePrev.items[beforePrev.items.length - 1]?.text.trim() ?? ""
          const hasIndentedSublist = prev.items.some((item) => item.level > 0)
          const introducesSublist =
            beforePrev.items.length === 1 || /[:：][*_]*\s*$/.test(lastOlText)
          if (hasIndentedSublist || introducesSublist) {
            start = (beforePrev.start ?? 1) + beforePrev.items.length
          }
        }
      }
      blocks.push({ type: "ol", start, items })
      continue
    }

    if (
      isTableRow(line) &&
      index + 1 < lines.length &&
      TABLE_SEPARATOR_PATTERN.test(lines[index + 1] ?? "") &&
      (lines[index + 1] ?? "").includes("-")
    ) {
      const rawHeader = splitTableRow(line)
      const separator = lines[index + 1] ?? ""
      index += 2
      const rawRows: string[][] = []
      while (index < lines.length) {
        const rowLine = lines[index] ?? ""
        if (rowLine.trim() === "" || !isTableRow(rowLine)) break
        rawRows.push(splitTableRow(rowLine))
        index += 1
      }
      const columnCount = Math.max(
        rawHeader.length,
        ...rawRows.map((row) => row.length)
      )
      const padRow = (cells: string[]): string[] => {
        if (cells.length >= columnCount) return cells.slice(0, columnCount)
        return [
          ...cells,
          ...Array.from({ length: columnCount - cells.length }, () => ""),
        ]
      }
      blocks.push({
        type: "table",
        header: padRow(rawHeader),
        alignments: parseTableAlignments(separator, columnCount),
        rows: rawRows.map(padRow),
      })
      continue
    }

    const paragraphLines: string[] = []
    while (index < lines.length) {
      const paragraphLine = lines[index] ?? ""
      if (paragraphLine.trim() === "" || startsBlock(paragraphLine)) break
      if (
        isTableRow(paragraphLine) &&
        index + 1 < lines.length &&
        TABLE_SEPARATOR_PATTERN.test(lines[index + 1] ?? "") &&
        (lines[index + 1] ?? "").includes("-")
      ) {
        break
      }
      paragraphLines.push(paragraphLine.trim())
      index += 1
    }
    blocks.push({ type: "paragraph", text: paragraphLines.join(" ") })
  }

  return blocks
}

export function parseInlineMarkdown(text: string): InlineToken[] {
  const tokens: InlineToken[] = []
  let lastIndex = 0
  let match: RegExpExecArray | null
  // A per-call regex keeps recursive inline parsing (bold/italic containing
  // links or code) from clobbering the outer match state.
  const pattern = new RegExp(INLINE_PATTERN_SOURCE.source, "gi")

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      tokens.push({ type: "text", value: text.slice(lastIndex, match.index) })
    }
    if (match[1] !== undefined) {
      tokens.push({ type: "text", value: match[1] })
    } else if (/^<br\s*\/?>$/i.test(match[0])) {
      tokens.push({ type: "br" })
    } else if (match[2] !== undefined && match[3] !== undefined) {
      tokens.push({ type: "link", text: match[2], url: match[3] })
    } else if (match[4] !== undefined || match[5] !== undefined) {
      tokens.push({
        type: "boldItalic",
        children: parseInlineMarkdown(match[4] ?? match[5] ?? ""),
      })
    } else if (match[6] !== undefined || match[7] !== undefined) {
      tokens.push({
        type: "bold",
        children: parseInlineMarkdown(match[6] ?? match[7] ?? ""),
      })
    } else if (match[8] !== undefined) {
      tokens.push({
        type: "strike",
        children: parseInlineMarkdown(match[8]),
      })
    } else if (match[9] !== undefined || match[10] !== undefined) {
      tokens.push({
        type: "italic",
        children: parseInlineMarkdown(match[9] ?? match[10] ?? ""),
      })
    } else if (match[11] !== undefined) {
      tokens.push({ type: "code", value: match[11] })
    }
    lastIndex = match.index + match[0].length
  }

  if (lastIndex < text.length) {
    tokens.push({ type: "text", value: text.slice(lastIndex) })
  }
  return tokens
}

/** Strips inline markdown syntax to plain text (used for width measurement). */
export function inlineMarkdownToPlainText(text: string): string {
  const flatten = (tokens: InlineToken[]): string =>
    tokens
      .map((token) => {
        switch (token.type) {
          case "text":
          case "code":
            return token.value
          case "link":
            return token.text
          case "br":
            return "\n"
          case "bold":
          case "italic":
          case "boldItalic":
          case "strike":
            return flatten(token.children)
        }
      })
      .join("")
  return flatten(parseInlineMarkdown(text))
}

/**
 * Computes normalized proportional column widths (each in [0, total], summing
 * to `total`) from header and cell plain-text lengths. Blends average and peak
 * lengths so descriptive columns expand without starving numeric columns or
 * breaking short Persian headers mid-word.
 */
export function computeProportionalColumnWidths(
  header: string[],
  rows: string[][],
  total: number
): number[] {
  const columnCount = header.length
  if (columnCount === 0) return []
  if (columnCount === 1) return [total]

  const weights = Array.from({ length: columnCount }, (_, colIndex) => {
    const headerLen = inlineMarkdownToPlainText(header[colIndex] ?? "").length
    let maxLen = headerLen
    let totalLen = headerLen
    let count = 1
    for (const row of rows) {
      const len = inlineMarkdownToPlainText(row[colIndex] ?? "").length
      if (len > maxLen) maxLen = len
      totalLen += len
      count += 1
    }
    const avgLen = totalLen / count
    // Ensure a sensible floor so single-word headers like "دسته‌بندی" don't break mid-word.
    const floor = Math.max(9, Math.min(16, headerLen + 3))
    return Math.max(floor, Math.min(36, avgLen * 0.65 + maxLen * 0.35))
  })

  const minColWidth = total / (columnCount * 2)
  const weightSum = weights.reduce((acc, w) => acc + w, 0)
  const rawWidths = weights.map((w) =>
    Math.max(minColWidth, (w / weightSum) * total)
  )
  const rawSum = rawWidths.reduce((acc, w) => acc + w, 0)
  return rawWidths.map((w) => (w / rawSum) * total)
}
