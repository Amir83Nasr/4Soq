import type { ReactNode } from "react"
import Link from "next/link"
import { Check } from "lucide-react"

import { cn } from "@workspace/ui/lib/utils"

import {
  parseInlineMarkdown,
  parseMarkdown,
  type HeadingLevel,
  type InlineToken,
  type TableAlignment,
} from "@/lib/analysis-markdown"

function renderTokens(tokens: InlineToken[], keyPrefix: string): ReactNode[] {
  return tokens.map((token, index) => {
    const key = `${keyPrefix}-${index}`
    switch (token.type) {
      case "text":
        return token.value
      case "br":
        return <br key={key} />
      case "link":
        if (token.url.startsWith("/") && !token.url.startsWith("//")) {
          return (
            <Link
              key={key}
              href={token.url}
              className="text-primary underline underline-offset-4 hover:text-primary/80"
            >
              {token.text}
            </Link>
          )
        }
        return (
          <a
            key={key}
            href={token.url}
            target="_blank"
            rel="noreferrer noopener"
            className="text-primary underline underline-offset-4"
          >
            {token.text}
          </a>
        )
      case "boldItalic":
        return (
          <strong key={key} className="font-semibold text-foreground italic">
            {renderTokens(token.children, `${key}-bi`)}
          </strong>
        )
      case "bold":
        return (
          <strong key={key} className="font-semibold text-foreground">
            {renderTokens(token.children, `${key}-b`)}
          </strong>
        )
      case "italic":
        return (
          <em key={key} className="italic">
            {renderTokens(token.children, `${key}-i`)}
          </em>
        )
      case "strike":
        return (
          <del key={key} className="line-through opacity-75">
            {renderTokens(token.children, `${key}-s`)}
          </del>
        )
      case "code":
        return (
          <code
            key={key}
            dir="ltr"
            className="rounded-md bg-muted px-1 py-0.5 font-mono text-[11px] text-foreground"
          >
            {token.value}
          </code>
        )
    }
  })
}

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  return renderTokens(parseInlineMarkdown(text), keyPrefix)
}

const HEADING_CLASSES: Record<HeadingLevel, string> = {
  1: "text-base font-bold leading-7",
  2: "text-[15px] font-bold leading-7",
  3: "text-sm font-semibold leading-6",
  4: "text-[13px] font-semibold leading-6",
}

const ALIGN_CLASSES: Record<TableAlignment, string> = {
  start: "text-start",
  center: "text-center",
  end: "text-end",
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
          case "ul": {
            const allTasks =
              block.items.length > 0 &&
              block.items.every((item) => item.checked !== undefined)
            return (
              <ul
                key={blockIndex}
                className={cn(
                  "flex flex-col gap-1 marker:text-muted-foreground",
                  allTasks ? "list-none ps-0" : "list-disc ps-5"
                )}
              >
                {block.items.map((item, itemIndex) => {
                  const isTask = item.checked !== undefined
                  const isLastItem =
                    isLast && itemIndex === block.items.length - 1
                  return (
                    <li
                      key={itemIndex}
                      className={cn(
                        "leading-7",
                        isTask && "flex list-none items-start gap-2",
                        isTask && !allTasks && "-ms-5"
                      )}
                      style={
                        item.level > 0
                          ? { marginInlineStart: `${item.level * 16}px` }
                          : undefined
                      }
                    >
                      {isTask ? (
                        <>
                          <span
                            aria-hidden="true"
                            className={cn(
                              "mt-1.5 flex size-4 shrink-0 items-center justify-center rounded-[5px] border transition-colors",
                              item.checked
                                ? "border-primary bg-primary text-primary-foreground"
                                : "border-muted-foreground/50 bg-background/60"
                            )}
                          >
                            {item.checked ? (
                              <Check className="size-3" strokeWidth={2.75} />
                            ) : null}
                          </span>
                          <span className="sr-only">
                            {item.checked ? "انجام‌شده:" : "انجام‌نشده:"}
                          </span>
                          <span
                            className={cn(
                              "min-w-0 flex-1",
                              item.checked &&
                                "text-muted-foreground line-through"
                            )}
                          >
                            {renderInline(
                              item.text,
                              `ul-${blockIndex}-${itemIndex}`
                            )}
                            {isLastItem ? cursor : null}
                          </span>
                        </>
                      ) : (
                        <>
                          {renderInline(
                            item.text,
                            `ul-${blockIndex}-${itemIndex}`
                          )}
                          {isLastItem ? cursor : null}
                        </>
                      )}
                    </li>
                  )
                })}
              </ul>
            )
          }
          case "ol":
            return (
              <ol
                key={blockIndex}
                start={
                  block.start && block.start !== 1 ? block.start : undefined
                }
                className="flex list-[persian] flex-col gap-1 ps-6 marker:text-muted-foreground"
              >
                {block.items.map((item, itemIndex) => (
                  <li
                    key={itemIndex}
                    className="leading-7"
                    style={
                      item.level > 0
                        ? { marginInlineStart: `${item.level * 16}px` }
                        : undefined
                    }
                  >
                    {renderInline(item.text, `ol-${blockIndex}-${itemIndex}`)}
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
                          className={cn(
                            "border-b border-border/70 px-2.5 py-1.5 font-semibold",
                            ALIGN_CLASSES[
                              block.alignments[cellIndex] ?? "start"
                            ]
                          )}
                        >
                          {renderInline(cell, `th-${blockIndex}-${cellIndex}`)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {block.rows.map((row, rowIndex) => {
                      const isLastRow = rowIndex === block.rows.length - 1
                      return (
                        <tr key={rowIndex}>
                          {row.map((cell, cellIndex) => (
                            <td
                              key={cellIndex}
                              className={cn(
                                "px-2.5 py-1.5 align-top",
                                !isLastRow && "border-b border-border/50",
                                ALIGN_CLASSES[
                                  block.alignments[cellIndex] ?? "start"
                                ]
                              )}
                            >
                              {renderInline(
                                cell,
                                `td-${blockIndex}-${rowIndex}-${cellIndex}`
                              )}
                            </td>
                          ))}
                        </tr>
                      )
                    })}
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
