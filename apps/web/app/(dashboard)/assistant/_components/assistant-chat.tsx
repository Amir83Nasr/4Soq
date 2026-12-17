"use client"

import type { FormEvent, KeyboardEvent } from "react"
import {
  ArrowUp,
  BellRing,
  CreditCard,
  MessageSquarePlus,
  PackageSearch,
  PieChart,
  RotateCcw,
  Scale,
  SlidersHorizontal,
  Sparkles,
  Square,
  TrendingUp,
  Warehouse,
  type LucideIcon,
} from "lucide-react"

import { PageHeader } from "@workspace/ui/layout/page-header"
import { Bubble, BubbleContent } from "@workspace/ui/primitives/bubble"
import { Button } from "@workspace/ui/primitives/button"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupTextarea,
} from "@workspace/ui/primitives/input-group"
import {
  Message,
  MessageContent,
  MessageFooter,
} from "@workspace/ui/primitives/message"
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from "@workspace/ui/primitives/message-scroller"
import { Spinner } from "@workspace/ui/primitives/spinner"

import { AnalysisMarkdown } from "@/components/ai/analysis-markdown"
import { CopyButton } from "@/components/copy-button"
import { GENERIC_ERROR_MESSAGE } from "@/lib/api"
import {
  retryLastAssistantMessage,
  sendAssistantMessage,
  setAssistantChatInput,
  startNewAssistantChat,
  stopAssistantGeneration,
  useAssistantChat,
} from "@/lib/assistant-chat-store"

const MAX_INPUT_CHARS = 8_000

const SUGGESTIONS: { icon: LucideIcon; prompt: string }[] = [
  {
    icon: TrendingUp,
    prompt: "خلاصه فروش، خرید و جریان نقدی ۳۰ روز اخیر",
  },
  {
    icon: PackageSearch,
    prompt: "فهرست کالاهای رو به اتمام و ناموجود",
  },
  {
    icon: Scale,
    prompt: "بیشترین اختلاف قیمت با رقبا در کدام کالاهاست؟",
  },
  {
    icon: Warehouse,
    prompt: "ارزش موجودی و سهم بخش‌های انبار چقدر است؟",
  },
  {
    icon: PieChart,
    prompt: "سهم فروش بخش‌ها و روند فروش ۳۰ روز اخیر",
  },
  {
    icon: BellRing,
    prompt: "پوشش قیمت رقبا و هشدارهای قیمتی چقدر است؟",
  },
  {
    icon: CreditCard,
    prompt: "پلن‌های فروش فعال و شرایط اقساطشان چیست؟",
  },
  {
    icon: SlidersHorizontal,
    prompt: "آستانه موجودی و درصد هشدار قیمت چقدر است؟",
  },
]

export function AssistantChat() {
  const { messages, busy, input } = useAssistantChat()

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    sendAssistantMessage(input)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (
      event.key === "Enter" &&
      !event.shiftKey &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault()
      sendAssistantMessage(input)
    }
  }

  const hasMessages = messages.length > 0

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <PageHeader
        title="دستیار هوشمند"
        subtitle="پرسش و پاسخ درباره داده‌های زنده پنل"
        actions={
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={startNewAssistantChat}
            disabled={!hasMessages && !busy}
            aria-label="گفتگوی جدید"
          >
            <MessageSquarePlus className="size-4" aria-hidden="true" />
            گفتگوی جدید
          </Button>
        }
      />
      <div
        aria-busy={busy}
        className="flex min-h-[24rem] min-w-0 flex-1 flex-col overflow-hidden rounded-2xl border bg-card shadow-sm ring-1 ring-foreground/10 md:min-h-0"
      >
        {hasMessages ? (
          <MessageScrollerProvider autoScroll defaultScrollPosition="end">
            <MessageScroller className="min-h-0 flex-1">
              <MessageScrollerViewport aria-label="گفتگوی دستیار">
                <MessageScrollerContent className="gap-5 px-4 py-6 md:px-5">
                  {messages.map((message) => (
                    <MessageScrollerItem
                      key={message.id}
                      messageId={message.id}
                    >
                      {message.role === "user" ? (
                        <Message align="end">
                          <MessageContent>
                            <Bubble align="end" variant="default">
                              <BubbleContent className="whitespace-pre-wrap">
                                {message.content}
                              </BubbleContent>
                            </Bubble>
                          </MessageContent>
                        </Message>
                      ) : (
                        <Message align="start">
                          <MessageContent className="min-w-0 flex-1">
                            {message.status === "streaming" &&
                            message.content === "" ? (
                              <div
                                role="status"
                                className="flex items-center gap-2 py-1 text-sm text-muted-foreground"
                              >
                                <Spinner active className="size-4" />
                                <span>در حال بررسی داده‌های پنل…</span>
                              </div>
                            ) : null}
                            {message.content !== "" ? (
                              <Bubble
                                variant="ghost"
                                align="start"
                                className="max-w-full"
                              >
                                <BubbleContent className="max-w-full">
                                  <AnalysisMarkdown
                                    content={message.content}
                                    streaming={message.status === "streaming"}
                                  />
                                </BubbleContent>
                              </Bubble>
                            ) : null}
                            {message.status === "error" ? (
                              <div
                                role="alert"
                                className="flex flex-col items-start gap-2 rounded-xl border border-destructive/30 bg-destructive/5 px-3 py-2.5 text-sm text-destructive"
                              >
                                <p>{message.error ?? GENERIC_ERROR_MESSAGE}</p>
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  onClick={retryLastAssistantMessage}
                                  disabled={busy}
                                  className="h-8 rounded-xl bg-background text-foreground"
                                >
                                  <RotateCcw
                                    className="size-3.5"
                                    aria-hidden="true"
                                  />
                                  تلاش دوباره
                                </Button>
                              </div>
                            ) : null}
                            {message.status === "stopped" ? (
                              <p className="text-xs text-muted-foreground">
                                پاسخ متوقف شد.
                              </p>
                            ) : null}
                            {message.status === "done" &&
                            message.content !== "" ? (
                              <MessageFooter className="px-0 pt-1">
                                <CopyButton
                                  text={message.content}
                                  label="کپی پاسخ"
                                  copiedLabel="کپی شد"
                                  variant="ghost"
                                  className="h-7 gap-1.5 rounded-xl border border-border/60 bg-muted/35 px-2.5 text-xs font-medium text-muted-foreground shadow-none hover:border-border hover:bg-muted hover:text-foreground"
                                />
                              </MessageFooter>
                            ) : null}
                          </MessageContent>
                        </Message>
                      )}
                    </MessageScrollerItem>
                  ))}
                </MessageScrollerContent>
              </MessageScrollerViewport>
              <MessageScrollerButton
                direction="end"
                aria-label="رفتن به آخرین پیام"
              />
            </MessageScroller>
          </MessageScrollerProvider>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-5 overflow-y-auto px-4 py-8 text-center">
            <div className="flex size-14 shrink-0 items-center justify-center rounded-2xl bg-primary/10 text-primary ring-1 ring-primary/15">
              <Sparkles className="size-7" aria-hidden="true" />
            </div>
            <div className="flex max-w-xl flex-col gap-1.5">
              <h2 className="text-lg font-bold tracking-tight">
                از داده‌های پنل بپرسید
              </h2>
              <p className="text-sm leading-6 text-muted-foreground">
                درباره فروش، خرید، موجودی، قیمت رقبا، کالاها و تنظیمات سؤال کنید؛
                پاسخ بر اساس اطلاعات زنده پنل چهارسوق ساخته می‌شود.
              </p>
            </div>
            <div className="grid w-full max-w-5xl gap-2 sm:grid-cols-2">
              {SUGGESTIONS.map((suggestion) => (
                <Button
                  key={suggestion.prompt}
                  type="button"
                  variant="outline"
                  disabled={busy}
                  onClick={() => sendAssistantMessage(suggestion.prompt)}
                  className="group/suggestion h-auto min-h-11 justify-start gap-2 rounded-xl px-2.5 py-2 text-start text-xs leading-6 font-normal whitespace-normal hover:border-primary/30 hover:bg-primary/5 sm:min-h-12 sm:gap-2.5 sm:px-3 sm:py-2.5 sm:text-[13px]"
                >
                  <span className="flex size-6 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary transition-colors group-hover/suggestion:bg-primary/15 sm:size-7">
                    <suggestion.icon className="size-3.5" aria-hidden="true" />
                  </span>
                  <span className="min-w-0 flex-1 whitespace-nowrap">
                    {suggestion.prompt}
                  </span>
                </Button>
              ))}
            </div>
          </div>
        )}
        <div className="border-t border-border/70 bg-card/80 p-3">
          <form
            onSubmit={handleSubmit}
            className="mx-auto flex w-full max-w-3xl flex-col gap-2"
          >
            <InputGroup className="rounded-2xl border-input bg-background shadow-xs">
              <InputGroupTextarea
                value={input}
                onChange={(event) => setAssistantChatInput(event.target.value)}
                onKeyDown={handleKeyDown}
                rows={1}
                maxLength={MAX_INPUT_CHARS}
                placeholder="پیام خود را بنویسید…"
                aria-label="متن پیام"
                className="max-h-44 min-h-11 px-4 py-2.5 leading-6"
              />
              <InputGroupAddon align="inline-end" className="pe-2.5">
                {busy ? (
                  <InputGroupButton
                    type="button"
                    size="icon-sm"
                    variant="secondary"
                    onClick={stopAssistantGeneration}
                    aria-label="توقف پاسخ"
                    title="توقف پاسخ"
                    className="rounded-xl"
                  >
                    <Square
                      className="size-3.5 fill-current"
                      aria-hidden="true"
                    />
                  </InputGroupButton>
                ) : (
                  <InputGroupButton
                    type="submit"
                    size="icon-sm"
                    variant="default"
                    disabled={input.trim() === ""}
                    aria-label="ارسال پیام"
                    title="ارسال پیام"
                    className="rounded-xl"
                  >
                    <ArrowUp className="size-4" aria-hidden="true" />
                  </InputGroupButton>
                )}
              </InputGroupAddon>
            </InputGroup>
            <p className="text-center text-[11px] leading-5 text-muted-foreground">
              پاسخ‌ها بر اساس داده‌های لحظه‌ای پنل ساخته می‌شوند؛ برای خط جدید
              Shift+Enter را بزنید.
            </p>
          </form>
        </div>
      </div>
    </div>
  )
}
