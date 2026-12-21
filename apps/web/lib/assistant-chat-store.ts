"use client"

import { useSyncExternalStore } from "react"

import {
  api,
  GENERIC_ERROR_MESSAGE,
  type AssistantChatMessage,
  type AssistantConversation,
  type AssistantSavedMessageInput,
} from "./api"

export type AssistantChatItem = {
  id: string
  role: "user" | "assistant"
  content: string
  status?: "streaming" | "done" | "stopped" | "error"
  modelId?: string | null
  error?: string
}

export interface AssistantChatState {
  messages: AssistantChatItem[]
  busy: boolean
  input: string
  conversationId: number | null
  conversationTitle: string | null
}

const INITIAL_STATE: AssistantChatState = {
  messages: [],
  busy: false,
  input: "",
  conversationId: null,
  conversationTitle: null,
}

const MAX_REQUEST_MESSAGES = 24
const MAX_REQUEST_CHARS = 30_000
const DEFAULT_TITLE = "گفتگوی ذخیره‌شده"
const AUTO_TITLE_MAX_CHARS = 80

// Module-level store: an in-flight reply and the conversation survive route
// changes, just like the analysis task store, until «گفتگوی جدید» resets it
// or a saved conversation is loaded from history.
let state = INITIAL_STATE
let activeRunId = 0
let activeController: AbortController | null = null
let nextMessageId = 0
const listeners = new Set<() => void>()

function emit() {
  for (const listener of listeners) listener()
}

function setState(patch: Partial<AssistantChatState>) {
  state = { ...state, ...patch }
  emit()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

function getSnapshot(): AssistantChatState {
  return state
}

function getServerSnapshot(): AssistantChatState {
  return INITIAL_STATE
}

function createId(): string {
  nextMessageId += 1
  return `assistant-message-${nextMessageId}`
}

/**
 * Keep the request inside the backend conversation bounds while preserving
 * completed turns. Error placeholders and empty assistant bubbles are dropped.
 */
function toRequestMessages(
  messages: AssistantChatItem[]
): AssistantChatMessage[] {
  const usable: AssistantChatMessage[] = []
  for (const message of messages) {
    if (message.role === "assistant") {
      if (message.status === "error" || message.content.trim() === "") continue
    }
    usable.push({ role: message.role, content: message.content.trim() })
  }
  let recent = usable.slice(-MAX_REQUEST_MESSAGES)
  while (recent.length > 1 && recent[0]?.role !== "user") {
    recent = recent.slice(1)
  }
  let total = recent.reduce((sum, message) => sum + message.content.length, 0)
  while (recent.length > 1 && total > MAX_REQUEST_CHARS) {
    const removed = recent[0]
    recent = recent.slice(1)
    total -= removed?.content.length ?? 0
  }
  return recent
}

export function getSavableAssistantMessages(
  messages: AssistantChatItem[]
): AssistantSavedMessageInput[] {
  const savable: AssistantSavedMessageInput[] = []
  for (const message of messages) {
    const content = message.content.trim()
    if (!content) continue
    if (message.role === "user") {
      savable.push({ role: "user", content, status: "done" })
      continue
    }
    if (message.status === "error" || message.status === "streaming") continue
    savable.push({
      role: "assistant",
      content,
      status: message.status === "stopped" ? "stopped" : "done",
      model_id: message.modelId ?? null,
    })
  }
  return savable
}

export function suggestAssistantConversationTitle(
  messages: AssistantChatItem[]
): string {
  const firstUser = messages.find(
    (message) => message.role === "user" && message.content.trim() !== ""
  )
  const source = firstUser?.content ?? messages[0]?.content ?? ""
  const collapsed = source.replace(/\s+/g, " ").trim()
  if (!collapsed) return DEFAULT_TITLE
  if (collapsed.length <= AUTO_TITLE_MAX_CHARS) return collapsed
  return `${collapsed.slice(0, AUTO_TITLE_MAX_CHARS - 1).trimEnd()}…`
}

async function runAssistantReply(
  history: AssistantChatMessage[],
  assistantId: string,
  conversationId: number | null
) {
  const runId = ++activeRunId
  const controller = new AbortController()
  activeController = controller
  setState({ busy: true })
  try {
    await api.streamAssistantChat(
      history,
      {
        onDelta: (text) => {
          if (activeRunId !== runId) return
          setState({
            messages: state.messages.map((message) =>
              message.id === assistantId
                ? {
                    ...message,
                    content: message.content + text,
                    status: "streaming",
                  }
                : message
            ),
          })
        },
        onDone: (done) => {
          if (activeRunId !== runId) return
          setState({
            messages: state.messages.map((message) =>
              message.id === assistantId
                ? {
                    ...message,
                    status: "done",
                    modelId: done.model || message.modelId || null,
                  }
                : message
            ),
          })
        },
      },
      controller.signal,
      conversationId
    )
    if (activeRunId !== runId) return
    setState({
      messages: state.messages.map((message) =>
        message.id === assistantId && message.status === "streaming"
          ? { ...message, status: "done" }
          : message
      ),
    })
  } catch (err) {
    if (activeRunId !== runId) return
    if (err instanceof DOMException && err.name === "AbortError") {
      const messages: AssistantChatItem[] = state.messages.flatMap(
        (message) => {
          if (message.id !== assistantId) return [message]
          return message.content.trim() === ""
            ? []
            : [{ ...message, status: "stopped" as const }]
        }
      )
      setState({ messages })
      return
    }
    const errorMessage =
      err instanceof Error && err.message.trim()
        ? err.message
        : GENERIC_ERROR_MESSAGE
    setState({
      messages: state.messages.map((message) =>
        message.id === assistantId
          ? { ...message, status: "error", error: errorMessage }
          : message
      ),
    })
  } finally {
    if (activeRunId === runId) {
      activeController = null
      setState({ busy: false })
    }
  }
}

export function useAssistantChat(): AssistantChatState {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot)
}

export function setAssistantChatInput(value: string) {
  if (state.input === value) return
  setState({ input: value })
}

export function sendAssistantMessage(text: string) {
  const content = text.trim()
  if (!content || state.busy) return
  const userMessage: AssistantChatItem = {
    id: createId(),
    role: "user",
    content,
    status: "done",
  }
  const assistantId = createId()
  const history = toRequestMessages([...state.messages, userMessage])
  const conversationId = state.conversationId
  setState({
    messages: [
      ...state.messages,
      userMessage,
      { id: assistantId, role: "assistant", content: "", status: "streaming" },
    ],
    input: "",
  })
  void runAssistantReply(history, assistantId, conversationId)
}

export function retryLastAssistantMessage() {
  if (state.busy) return
  let failedIndex = -1
  for (let index = state.messages.length - 1; index >= 0; index -= 1) {
    const message = state.messages[index]
    if (message?.role === "assistant" && message.status === "error") {
      failedIndex = index
      break
    }
  }
  if (failedIndex < 0) return
  const base = state.messages.slice(0, failedIndex)
  const last = base.at(-1)
  if (!last || last.role !== "user") return
  const assistantId = createId()
  const history = toRequestMessages(base)
  const conversationId = state.conversationId
  setState({
    messages: [
      ...base,
      { id: assistantId, role: "assistant", content: "", status: "streaming" },
    ],
  })
  void runAssistantReply(history, assistantId, conversationId)
}

export function stopAssistantGeneration() {
  activeController?.abort()
}

export function startNewAssistantChat() {
  activeRunId += 1
  activeController?.abort()
  activeController = null
  setState({
    messages: [],
    busy: false,
    input: "",
    conversationId: null,
    conversationTitle: null,
  })
}

export function markAssistantConversationSaved(conversation: {
  id: number
  title: string
}) {
  setState({
    conversationId: conversation.id,
    conversationTitle: conversation.title,
  })
}

export function loadAssistantConversation(conversation: AssistantConversation) {
  activeRunId += 1
  activeController?.abort()
  activeController = null
  setState({
    messages: conversation.messages.map((message) => ({
      id: createId(),
      role: message.role,
      content: message.content,
      status: message.status,
      modelId: message.model_id,
    })),
    busy: false,
    input: "",
    conversationId: conversation.id,
    conversationTitle: conversation.title,
  })
}

export function updateAssistantConversationTitle(
  conversationId: number,
  title: string
) {
  if (state.conversationId !== conversationId) return
  setState({ conversationTitle: title })
}

export function detachAssistantConversation(conversationId: number) {
  if (state.conversationId !== conversationId) return
  setState({ conversationId: null, conversationTitle: null })
}
