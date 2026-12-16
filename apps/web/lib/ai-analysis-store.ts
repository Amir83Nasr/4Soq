"use client"

import { useEffect, useSyncExternalStore } from "react"
import { toast } from "@workspace/ui/primitives/sonner"

import type { AIStreamDone, AIStreamHandlers } from "./api"

export type AITaskPhase = "reading" | "writing"
export type AITaskStatus = "running" | "done" | "error" | "stopped"

export interface AITaskState {
  phase: AITaskPhase
  status: AITaskStatus
  content: string
  done: AIStreamDone | null
  generatedAt: Date | null
  error: string | null
}

export interface AITaskOptions {
  /** Persian noun phrase used in the completion toast, e.g. "تحلیل داشبورد". */
  notifyLabel: string
  /** Keep the previous content visible until the first new delta arrives. */
  preserveContent?: boolean
  /** Content shown while a preserved regeneration is still reading. */
  initialContent?: string
  errorMessage: string
}

interface TaskEntry {
  state: AITaskState
  controller: AbortController | null
  runId: number
}

type TaskRunner = (
  handlers: AIStreamHandlers,
  signal: AbortSignal
) => Promise<void>

// Module-level store: in-flight analyses outlive dialogs and route changes,
// so navigating away never cancels a stream the user did not stop.
const entries = new Map<string, TaskEntry>()
const listeners = new Set<() => void>()
const watchers = new Map<string, number>()

function emit() {
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

function setState(key: string, entry: TaskEntry, patch: Partial<AITaskState>) {
  if (entries.get(key) !== entry) return
  entry.state = { ...entry.state, ...patch }
  emit()
}

export function startAITask(
  key: string,
  options: AITaskOptions,
  run: TaskRunner
) {
  const existing = entries.get(key)
  if (existing?.state.status === "running") return

  const controller = new AbortController()
  const entry: TaskEntry = {
    controller,
    runId: (existing?.runId ?? 0) + 1,
    state: {
      phase: "reading",
      status: "running",
      content: options.preserveContent
        ? (options.initialContent ?? existing?.state.content ?? "")
        : "",
      done: null,
      generatedAt: null,
      error: null,
    },
  }
  entries.set(key, entry)
  emit()

  const startedAt = new Date()
  let firstChunk = true
  const runId = entry.runId

  void (async () => {
    try {
      await run(
        {
          onDelta: (chunk) => {
            if (entries.get(key) !== entry || entry.runId !== runId) return
            const replace = firstChunk && options.preserveContent === true
            firstChunk = false
            setState(key, entry, {
              phase: "writing",
              content: replace ? chunk : entry.state.content + chunk,
              generatedAt: startedAt,
              error: null,
            })
          },
          onDone: (done) => {
            if (entries.get(key) !== entry || entry.runId !== runId) return
            setState(key, entry, {
              done,
              generatedAt: done.generated_at
                ? new Date(done.generated_at)
                : entry.state.generatedAt,
            })
          },
        },
        controller.signal
      )
      if (entries.get(key) !== entry || entry.runId !== runId) return
      if (entry.state.status !== "running") return
      entry.controller = null
      entry.state = { ...entry.state, status: "done" }
      emit()
      // Keep the completion notice on screen until the user closes it.
      toast.success(`${options.notifyLabel} آماده شد.`, {
        duration: Infinity,
        closeButton: true,
      })
    } catch (err) {
      if (entries.get(key) !== entry || entry.runId !== runId) return
      entry.controller = null
      if (err instanceof DOMException && err.name === "AbortError") {
        if (entry.state.status === "running") {
          entry.state = { ...entry.state, status: "stopped" }
          emit()
        }
        return
      }
      const message = err instanceof Error ? err.message : options.errorMessage
      entry.state = { ...entry.state, status: "error", error: message }
      emit()
      if ((watchers.get(key) ?? 0) === 0) toast.error(message)
    }
  })()
}

export function stopAITask(key: string) {
  const entry = entries.get(key)
  if (!entry || entry.state.status !== "running") return
  const controller = entry.controller
  entry.controller = null
  entry.state = { ...entry.state, status: "stopped" }
  emit()
  controller?.abort()
}

export function clearAITask(key: string) {
  const entry = entries.get(key)
  if (!entry) return
  entries.delete(key)
  if (entry.state.status === "running") entry.controller?.abort()
  emit()
}

export function useAITask(key: string): AITaskState | null {
  const task = useSyncExternalStore(
    subscribe,
    () => entries.get(key)?.state ?? null,
    () => null
  )

  useEffect(() => {
    watchers.set(key, (watchers.get(key) ?? 0) + 1)
    return () => {
      const next = (watchers.get(key) ?? 1) - 1
      if (next <= 0) watchers.delete(key)
      else watchers.set(key, next)
    }
  }, [key])

  return task
}
