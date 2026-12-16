import type { ReactNode } from "react"

import { cn } from "@workspace/ui/lib/utils"

type HeadingLevel = 1 | 2 | 3 | 4

type MarkdownBlock =
  | { type: "heading"; level: HeadingLevel; text: string }
  | { type: "paragraph"; text: string }
  | { type: "quote"; text: string }
  | { type: "code"; lines: string[] }
  | { type: "ul"; items: string[] }
  | { type: "ol"; items: string[] }
  | { type: "table"; header: string[]; rows: string[][] }
  | { type: "hr" }

const HEADING_PATTERN = /^\s{0,3}(#{1,6})\s+(.*)$/
const HR_PATTERN = /^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/
const QUOTE_PATTERN = /^\s*>\s?(.*)$/
const UL_PATTERN = /^\s*[-*+]\s+(.*)$/
const OL_PATTERN = /^\s*\d+[.)]\s+(.*)$/
const FENCE_PATTERN = /^\s*```/
const TABLE_SEPARATOR_PATTERN =
  /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/

function isTableRow(line: string): boolean {
  return line.includes("|")
}

function splitTableRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim())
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

function parseMarkdown(source: string): MarkdownBlock[] {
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
      const items: string[] = []
      while (index < lines.length && UL_PATTERN.test(lines[index] ?? "")) {
        items.push(UL_PATTERN.exec(lines[index] ?? "")?.[1] ?? "")
        index += 1
      }
      blocks.push({ type: "ul", items })
      continue
    }

    if (OL_PATTERN.test(line)) {
      const items: string[] = []
      while (index < lines.length && OL_PATTERN.test(lines[index] ?? "")) {
        items.push(OL_PATTERN.exec(lines[index] ?? "")?.[1] ?? "")
        index += 1
      }
      blocks.push({ type: "ol", items })
      continue
    }

    if (
      isTableRow(line) &&
      index + 1 < lines.length &&
      TABLE_SEPARATOR_PATTERN.test(lines[index + 1] ?? "") &&
      (lines[index + 1] ?? "").includes("-")
    ) {
      const header = splitTableRow(line)
      index += 2
      const rows: string[][] = []
      while (index < lines.length) {
        const rowLine = lines[index] ?? ""
        if (rowLine.trim() === "" || !isTableRow(rowLine)) break
        rows.push(splitTableRow(rowLine))
        index += 1
      }
      blocks.push({ type: "table", header, rows })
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

const INLINE_PATTERN_SOURCE =
  /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\*\*([^*]+)\*\*|__([^_]+)__|\*([^*\n]+)\*|_([^_\n]+)_|`([^`]+)`/

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = []
  let lastIndex = 0
  let match: RegExpExecArray | null
  let token = 0
  // A per-call regex keeps recursive inline rendering (bold/italic containing
  // links or code) from clobbering the outer match state.
  const pattern = new RegExp(INLINE_PATTERN_SOURCE.source, "g")

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index))
    }
    const key = `${keyPrefix}-${token}`
    token += 1
    if (match[1] && match[2]) {
      nodes.push(
        <a
          key={key}
          href={match[2]}
          target="_blank"
          rel="noreferrer noopener"
          className="text-primary underline underline-offset-4"
        >
          {match[1]}
        </a>
      )
    } else if (match[3] ?? match[4]) {
      nodes.push(
        <strong key={key} className="font-semibold text-foreground">
          {renderInline(match[3] ?? match[4] ?? "", `${key}-b`)}
        </strong>
      )
    } else if (match[5] ?? match[6]) {
      nodes.push(
        <em key={key} className="italic">
          {renderInline(match[5] ?? match[6] ?? "", `${key}-i`)}
        </em>
      )
    } else if (match[7]) {
      nodes.push(
        <code
          key={key}
          dir="ltr"
          className="rounded-md bg-muted px-1 py-0.5 font-mono text-[11px] text-foreground"
        >
          {match[7]}
        </code>
      )
    }
    lastIndex = match.index + match[0].length
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }
  return nodes
}

const HEADING_CLASSES: Record<HeadingLevel, string> = {
  1: "text-base font-bold leading-7",
  2: "text-[15px] font-bold leading-7",
  3: "text-sm font-semibold leading-6",
  4: "text-[13px] font-semibold leading-6",
}

function StreamingCursor() {
  return (
    <span
      aria-hidden="true"
      className="ms-0.5 inline-block h-4 w-1 animate-pulse bg-primary align-middle"
    />
  )
}

/**
 * Renders the AI analysis markdown as React elements (no raw HTML injection).
 * Headings drop their `#` markers, lists/blockquotes/tables get consistent
 * spacing, and the gap between a heading and its body stays tight.
 */
export function AnalysisMarkdown({
  content,
  streaming = false,
  className,
}: {
  content: string
  streaming?: boolean
  className?: string
}) {
  const blocks = parseMarkdown(content)

  return (
    <div
      dir="rtl"
      className={cn(
        "flex flex-col gap-2 text-[13px] leading-7 break-words",
        className
      )}
    >
      {blocks.map((block, blockIndex) => {
        const isLast = blockIndex === blocks.length - 1
        const cursor = streaming && isLast ? <StreamingCursor /> : null

        switch (block.type) {
          case "heading": {
            const Tag = `h${block.level}` as "h1" | "h2" | "h3" | "h4"
            return (
              <Tag
                key={blockIndex}
                className={cn(
                  "mt-1 text-foreground first:mt-0",
                  HEADING_CLASSES[block.level]
                )}
              >
                {renderInline(block.text, `h-${blockIndex}`)}
                {cursor}
              </Tag>
            )
          }
          case "paragraph":
            return (
              <p key={blockIndex} className="leading-7">
                {renderInline(block.text, `p-${blockIndex}`)}
                {cursor}
              </p>
            )
          case "quote":
            return (
              <blockquote
                key={blockIndex}
                className="border-s-2 border-primary/40 ps-3 text-muted-foreground"
              >
                {renderInline(block.text, `q-${blockIndex}`)}
                {cursor}
              </blockquote>
            )
          case "code":
            return (
              <pre
                key={blockIndex}
                dir="ltr"
                className="overflow-x-auto rounded-xl border border-border/70 bg-muted/50 p-2.5 text-start font-mono text-xs leading-6"
              >
                <code>{block.lines.join("\n")}</code>
              </pre>
            )
          case "ul":
            return (
              <ul
                key={blockIndex}
                className="flex list-disc flex-col gap-1 ps-5 marker:text-muted-foreground"
              >
                {block.items.map((item, itemIndex) => (
                  <li key={itemIndex} className="leading-7">
                    {renderInline(item, `ul-${blockIndex}-${itemIndex}`)}
                    {isLast && itemIndex === block.items.length - 1
                      ? cursor
                      : null}
                  </li>
                ))}
              </ul>
            )
          case "ol":
            return (
              <ol
                key={blockIndex}
                className="flex list-decimal flex-col gap-1 ps-5 marker:text-muted-foreground"
              >
                {block.items.map((item, itemIndex) => (
                  <li key={itemIndex} className="leading-7">
                    {renderInline(item, `ol-${blockIndex}-${itemIndex}`)}
                    {isLast && itemIndex === block.items.length - 1
                      ? cursor
                      : null}
                  </li>
                ))}
              </ol>
            )
          case "table":
            return (
              <div
                key={blockIndex}
                className="overflow-x-auto rounded-xl border border-border/70"
              >
                <table className="min-w-full border-collapse text-xs leading-6">
                  <thead className="bg-muted/40">
                    <tr>
                      {block.header.map((cell, cellIndex) => (
                        <th
                          key={cellIndex}
                          className="border-b border-border/70 px-2.5 py-1.5 text-start font-semibold"
                        >
                          {renderInline(cell, `th-${blockIndex}-${cellIndex}`)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {block.rows.map((row, rowIndex) => (
                      <tr key={rowIndex}>
                        {row.map((cell, cellIndex) => (
                          <td
                            key={cellIndex}
                            className="border-b border-border/50 px-2.5 py-1.5 align-top last:border-b-0"
                          >
                            {renderInline(
                              cell,
                              `td-${blockIndex}-${rowIndex}-${cellIndex}`
                            )}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          case "hr":
            return <hr key={blockIndex} className="my-0.5 border-border/70" />
        }
      })}
    </div>
  )
}
