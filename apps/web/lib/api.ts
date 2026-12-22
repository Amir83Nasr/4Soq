/* Typed fetch client for the Charsooq FastAPI contract (OpenAPI-derived shapes).
   Browser always calls same-origin /api/* (Next rewrites to FastAPI);
   proxy keeps the session cookie first-party. No cross-site fetch. */

import { toPersianDigits } from "@workspace/ui/lib/number"

import { createTtlCache } from "./api-cache"
import {
  buildCompetitorListingsExportParams,
  buildProductExportParams,
  buildProductParams,
  type CompetitorExportFilters,
  type ProductExportOptions,
} from "./api-params"
import type {
  AISettings,
  AISettingsUpdate,
  AIStreamDone,
  AITestResult,
  AnalysisHistoryCreate,
  AnalysisHistoryEntry,
  AnalysisHistoryItem,
  AnalysisHistoryScope,
  AnalysisReport,
  ApiError,
  AssistantChatMessage,
  AssistantConversation,
  AssistantConversationCreate,
  AssistantConversationItem,
  BackupRecord,
  BackupSettings,
  BackupSettingsUpdate,
  CardexPeriodKey,
  CatalogSection,
  CategoryOut,
  CompetitorGap,
  CompetitorListing,
  CompetitorStore,
  CompetitorSyncStatus,
  DashboardActivity,
  DashboardAnalysisFilters,
  DashboardOverview,
  DashboardSummary,
  InventorySummary,
  MeOut,
  ProductAnalysisReport,
  ProductCardex,
  ProductFilters,
  ProductOut,
  ProductPage,
  ProductPinUpdate,
  ProductPriceBoundsUpdate,
  ReportFilters,
  ReportKind,
  ReportOut,
  SaleTypeOut,
  SaleTypeUpdate,
  SettingsOut,
  SettingsUpdate,
  SyncRun,
  SyncStatus,
  ParsinaConnectionOut,
  ParsinaConnectionUpdate,
  PricingMode,
  UserCreate,
  UserOut,
} from "./api-types"

export type * from "./api-types"

// Default request timeout so a hung API never leaves a page spinning forever.
// Callers with their own AbortSignal (poller cleanup) still win on abort.
const REQUEST_TIMEOUT_MS = 15_000
// Archives are streamed and verified server-side, so an upload gets longer.
const UPLOAD_TIMEOUT_MS = 10 * 60_000
// An AI reply may include reasoning tokens; give the provider room to answer.
const AI_TEST_TIMEOUT_MS = 120_000
// Slightly above the API's 300s stream ceiling and Next proxyTimeout (300s) so
// the backend emits its own terminal error frame before the browser gives up.
const AI_STREAM_TIMEOUT_MS = 320_000
// Competitor page checks wait for each store's politeness slot and walk
// redirects, so a synchronous per-product check can outlast the default.
const COMPETITOR_CHECK_TIMEOUT_MS = 180_000
// How often the owner's backup screen refreshes while work is in flight.
export const BACKUP_POLL_MS = 3_000

export class ApiRequestError extends Error {
  status: number
  code?: string
  details?: Record<string, string[]>

  constructor(
    status: number,
    message: string,
    code?: string,
    details?: Record<string, string[]>
  ) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

async function request<T>(
  path: string,
  init?: RequestInit,
  timeoutMs: number = REQUEST_TIMEOUT_MS
): Promise<T> {
  const timeout = AbortSignal.timeout(timeoutMs)
  const signal = init?.signal
    ? AbortSignal.any([init.signal, timeout])
    : timeout
  let res: Response
  try {
    res = await fetch(path, {
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      ...init,
      signal,
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === "TimeoutError") {
      throw new ApiRequestError(0, "پاسخ سرور طول کشید. لطفاً دوباره تلاش کنید.")
    }
    if (err instanceof DOMException && err.name === "AbortError") throw err
    throw new ApiRequestError(
      0,
      "اتصال به سرور برقرار نشد. اتصال اینترنت را بررسی کنید."
    )
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as ApiError | null
    throw toApiError(res.status, body)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

// ── Persian error mapping (never surface raw fetch/HTML/English errors) ──

export const GENERIC_ERROR_MESSAGE = "خطایی رخ داد. لطفاً دوباره تلاش کنید."

const STATUS_FALLBACK: Record<number, string> = {
  400: "درخواست نامعتبر است.",
  401: "نام کاربری یا گذرواژه نادرست است.",
  403: "دسترسی ندارید.",
  404: "یافت نشد.",
  409: "این مقدار قبلاً ثبت شده است.",
  422: "خطای اعتبارسنجی",
  429: "تلاش‌های مکرر؛ لطفاً بعداً تلاش کنید.",
}

function toApiError(status: number, body: ApiError | null): ApiRequestError {
  const raw = body?.error?.message?.trim()
  const message =
    raw && /[؀-ۿ]/.test(raw)
      ? raw
      : (STATUS_FALLBACK[status] ?? GENERIC_ERROR_MESSAGE)
  return new ApiRequestError(
    status,
    toPersianDigits(message),
    body?.error?.code,
    body?.error?.details
  )
}

// ── AI streaming (SSE over fetch; owner only) ──

export type AIStreamHandlers = {
  onDelta: (text: string) => void
  onDone: (done: AIStreamDone) => void
}

type SSEFrame = { event: string; data: string }

function parseSSEFrame(block: string): SSEFrame {
  let event = "message"
  const data: string[] = []
  for (const rawLine of block.split("\n")) {
    const line = rawLine.endsWith("\r") ? rawLine.slice(0, -1) : rawLine
    if (line === "" || line.startsWith(":")) continue
    if (line.startsWith("event:")) {
      event = line.slice(6).trim()
    } else if (line.startsWith("data:")) {
      data.push(line.slice(5).replace(/^ /, ""))
    }
  }
  return { event, data: data.join("\n") }
}

async function streamAIRequest(
  path: string,
  body: unknown,
  handlers: AIStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const timeout = AbortSignal.timeout(AI_STREAM_TIMEOUT_MS)
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout
  let res: Response
  try {
    res = await fetch(path, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(body),
      signal: combined,
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err
    if (err instanceof DOMException && err.name === "TimeoutError") {
      throw new ApiRequestError(0, "پاسخ سرور طول کشید. لطفاً دوباره تلاش کنید.")
    }
    throw new ApiRequestError(
      0,
      "اتصال به سرور برقرار نشد. اتصال اینترنت را بررسی کنید."
    )
  }
  if (!res.ok) {
    const payload = (await res.json().catch(() => null)) as ApiError | null
    throw toApiError(res.status, payload)
  }
  if (!res.body) throw new ApiRequestError(0, GENERIC_ERROR_MESSAGE)

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ""
  let completed = false

  const handleFrame = (frame: SSEFrame) => {
    if (!frame.data) return
    let payload: unknown
    try {
      payload = JSON.parse(frame.data)
    } catch {
      throw new ApiRequestError(0, "پاسخ سرویس هوش مصنوعی قابل خواندن نبود.")
    }
    if (frame.event === "delta") {
      const text = (payload as { text?: unknown }).text
      if (typeof text === "string" && text !== "") handlers.onDelta(text)
      return
    }
    if (frame.event === "done") {
      const done = payload as {
        model?: unknown
        latency_ms?: unknown
        generated_at?: unknown
      }
      if (
        typeof done.model !== "string" ||
        typeof done.latency_ms !== "number"
      ) {
        throw new ApiRequestError(0, "پاسخ سرویس هوش مصنوعی ناقص بود.")
      }
      completed = true
      handlers.onDone({
        model: done.model,
        latency_ms: done.latency_ms,
        ...(typeof done.generated_at === "string"
          ? { generated_at: done.generated_at }
          : {}),
      })
      return
    }
    if (frame.event === "error") {
      const message = (payload as { message?: unknown }).message
      throw new ApiRequestError(
        0,
        typeof message === "string" && message.trim()
          ? message
          : GENERIC_ERROR_MESSAGE
      )
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let separator = buffer.indexOf("\n\n")
      while (separator !== -1) {
        const block = buffer.slice(0, separator)
        buffer = buffer.slice(separator + 2)
        handleFrame(parseSSEFrame(block))
        separator = buffer.indexOf("\n\n")
      }
    }
    buffer += decoder.decode()
    if (buffer.trim() !== "") handleFrame(parseSSEFrame(buffer))
    if (!completed) {
      throw new ApiRequestError(
        0,
        "پاسخ سرویس هوش مصنوعی کامل نشد؛ دوباره تلاش کنید."
      )
    }
  } catch (err) {
    if (err instanceof ApiRequestError) throw err
    if (err instanceof DOMException && err.name === "AbortError") throw err
    if (err instanceof DOMException && err.name === "TimeoutError") {
      throw new ApiRequestError(
        0,
        "پاسخ سرویس هوش مصنوعی طول کشید. لطفاً دوباره تلاش کنید."
      )
    }
    throw new ApiRequestError(
      0,
      "ارتباط با سرویس هوش مصنوعی پیش از پایان پاسخ قطع شد؛ دوباره تلاش کنید."
    )
  } finally {
    reader.releaseLock()
  }
}

// Coalesces concurrent settings reads (the settings page mounts six cards
// at once) and reuses the result across navigations. Errors are never cached;
// saves refresh the entry below. Settings change rarely and every save
// refreshes this entry, so a longer TTL keeps route mounts from issuing a
// background read on every visit.
const SETTINGS_TTL_MS = 5 * 60_000
const settingsCache = createTtlCache<SettingsOut>(SETTINGS_TTL_MS)

export const api = {
  login(username: string, password: string) {
    return request<{ ok: boolean }>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    })
  },
  settings() {
    return settingsCache.get(() => request<SettingsOut>("/api/v1/settings"))
  },
  updateSettings(patch: SettingsUpdate) {
    return request<SettingsOut>("/api/v1/settings", {
      method: "PUT",
      body: JSON.stringify(patch),
    }).then((data) => {
      settingsCache.set(data)
      return data
    })
  },
  // ── AI (management; report reading is open to every signed-in account) ──
  // The API key is write-only; an empty string keeps the stored one.
  aiSettings() {
    return request<AISettings>("/api/v1/ai/settings")
  },
  updateAISettings(patch: AISettingsUpdate) {
    return request<AISettings>("/api/v1/ai/settings", {
      method: "PUT",
      body: JSON.stringify(patch),
    })
  },
  testAIConnection(prompt: string) {
    return request<AITestResult>(
      "/api/v1/ai/test",
      { method: "POST", body: JSON.stringify({ prompt }) },
      AI_TEST_TIMEOUT_MS
    )
  },
  /** Owner-only SSE stream; resolves after the terminal `done` event. */
  streamAIConnection(
    prompt: string,
    handlers: AIStreamHandlers,
    signal?: AbortSignal
  ) {
    return streamAIRequest("/api/v1/ai/stream", { prompt }, handlers, signal)
  },
  /**
   * SSE stream of a panel-assistant reply. The backend builds the live panel
   * context; the client sends only the conversation messages and an optional
   * saved `conversation_id` to append turns to.
   */
  streamAssistantChat(
    messages: AssistantChatMessage[],
    handlers: AIStreamHandlers,
    signal?: AbortSignal,
    conversationId?: number | null
  ) {
    const body =
      conversationId != null
        ? { messages, conversation_id: conversationId }
        : { messages }
    return streamAIRequest("/api/v1/ai/chat", body, handlers, signal)
  },
  /** Saved assistant conversations owned by the current management account. */
  assistantConversations(query = "") {
    const trimmed = query.trim()
    const suffix = trimmed
      ? `?${new URLSearchParams({ q: trimmed }).toString()}`
      : ""
    return request<AssistantConversationItem[]>(
      `/api/v1/ai/assistant/conversations${suffix}`
    )
  },
  assistantConversation(conversationId: number) {
    return request<AssistantConversation>(
      `/api/v1/ai/assistant/conversations/${conversationId}`
    )
  },
  saveAssistantConversation(payload: AssistantConversationCreate) {
    return request<AssistantConversation>(
      "/api/v1/ai/assistant/conversations",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    )
  },
  renameAssistantConversation(conversationId: number, title: string) {
    return request<AssistantConversationItem>(
      `/api/v1/ai/assistant/conversations/${conversationId}`,
      {
        method: "PATCH",
        body: JSON.stringify({ title }),
      }
    )
  },
  deleteAssistantConversation(conversationId: number) {
    return request<void>(
      `/api/v1/ai/assistant/conversations/${conversationId}`,
      { method: "DELETE" }
    )
  },
  /**
   * Owner-only SSE stream of one product's analysis. The backend builds the
   * context; sending no body here is deliberate — the client cannot inject
   * a prompt or data.
   */
  streamProductAnalysis(
    productId: number,
    handlers: AIStreamHandlers,
    signal?: AbortSignal
  ) {
    return streamAIRequest(
      `/api/v1/ai/products/${productId}/analysis`,
      {},
      handlers,
      signal
    )
  },
  /**
   * SSE stream of the dashboard analysis for the selected window. Context and
   * prompt are built server-side; the client sends only the window filters.
   */
  streamDashboardAnalysis(
    filters: DashboardAnalysisFilters,
    handlers: AIStreamHandlers,
    signal?: AbortSignal
  ) {
    return streamAIRequest(
      "/api/v1/ai/dashboard/analysis",
      filters,
      handlers,
      signal
    )
  },
  /** SSE stream of one report's analysis for the active page filters. */
  streamReportAnalysis(
    kind: ReportKind,
    filters: ReportFilters,
    handlers: AIStreamHandlers,
    signal?: AbortSignal
  ) {
    return streamAIRequest(
      `/api/v1/ai/reports/${kind}/analysis`,
      filters,
      handlers,
      signal
    )
  },
  dashboardAnalysisReport(window?: {
    period?: CardexPeriodKey
    from_date?: string
    to_date?: string
  }) {
    const params = new URLSearchParams()
    if (window?.period) params.set("period", window.period)
    if (window?.period === "custom" && window.from_date && window.to_date) {
      params.set("from_date", window.from_date)
      params.set("to_date", window.to_date)
    }
    const query = params.toString()
    return request<AnalysisReport>(
      `/api/v1/ai/dashboard/analysis/report${query ? `?${query}` : ""}`
    )
  },
  deleteDashboardAnalysisReport(window?: {
    period?: CardexPeriodKey
    from_date?: string
    to_date?: string
  }) {
    const params = new URLSearchParams()
    if (window?.period) params.set("period", window.period)
    if (window?.period === "custom" && window.from_date && window.to_date) {
      params.set("from_date", window.from_date)
      params.set("to_date", window.to_date)
    }
    const query = params.toString()
    return request<void>(
      `/api/v1/ai/dashboard/analysis/report${query ? `?${query}` : ""}`,
      { method: "DELETE" }
    )
  },
  reportAnalysisReport(kind: ReportKind, filters: ReportFilters = {}) {
    return request<AnalysisReport>(
      `/api/v1/ai/reports/${kind}/analysis/report${reportQuery(filters)}`
    )
  },
  deleteReportAnalysisReport(kind: ReportKind, filters: ReportFilters = {}) {
    return request<void>(
      `/api/v1/ai/reports/${kind}/analysis/report${reportQuery(filters)}`,
      { method: "DELETE" }
    )
  },
  /** Named analysis history for one section, newest first. */
  analysisHistory(scope: AnalysisHistoryScope) {
    const params = new URLSearchParams({ scope })
    return request<AnalysisHistoryItem[]>(
      `/api/v1/ai/analysis/history?${params.toString()}`
    )
  },
  analysisHistoryEntry(entryId: number) {
    return request<AnalysisHistoryEntry>(
      `/api/v1/ai/analysis/history/${entryId}`
    )
  },
  saveAnalysisHistory(payload: AnalysisHistoryCreate) {
    return request<AnalysisHistoryEntry>("/api/v1/ai/analysis/history", {
      method: "POST",
      body: JSON.stringify(payload),
    })
  },
  renameAnalysisHistory(entryId: number, name: string) {
    return request<AnalysisHistoryEntry>(
      `/api/v1/ai/analysis/history/${entryId}`,
      {
        method: "PATCH",
        body: JSON.stringify({ name }),
      }
    )
  },
  deleteAnalysisHistory(entryId: number) {
    return request<void>(`/api/v1/ai/analysis/history/${entryId}`, {
      method: "DELETE",
    })
  },
  productAnalysisReport(productId: number) {
    return request<ProductAnalysisReport>(
      `/api/v1/ai/products/${productId}/analysis/report`
    )
  },
  deleteProductAnalysisReport(productId: number) {
    return request<void>(`/api/v1/ai/products/${productId}/analysis/report`, {
      method: "DELETE",
    })
  },
  // Backup data is deliberately outside the five-minute settings cache: the
  // owner sees live archive state and restore progress.
  backupSettings() {
    return request<BackupSettings>("/api/v1/settings/backup")
  },
  updateBackupSettings(patch: BackupSettingsUpdate) {
    return request<BackupSettings>("/api/v1/settings/backup", {
      method: "PUT",
      body: JSON.stringify(patch),
    })
  },
  backups() {
    return request<BackupRecord[]>("/api/v1/backups")
  },
  /** Queue a full dump; the API returns 202 and the worker finishes it. */
  queueBackup() {
    return request<BackupRecord>("/api/v1/backups", { method: "POST" })
  },
  /** Upload a `pg_dump --format=custom` archive for a later restore. */
  uploadBackup(file: File) {
    const body = new FormData()
    body.append("file", file)
    return request<BackupRecord>(
      "/api/v1/backups/upload",
      // Let the browser set the multipart boundary.
      { method: "POST", body, headers: {} },
      UPLOAD_TIMEOUT_MS
    )
  },
  /** Download URL — pass to `downloadFile`; never to `request`. */
  backupDownloadUrl(id: number) {
    return `/api/v1/backups/${id}/download`
  },
  /** Permanently remove one stored archive and its metadata. */
  deleteBackup(id: number) {
    return request<void>(`/api/v1/backups/${id}`, { method: "DELETE" })
  },
  /** Start a data restore from one verified archive; the worker runs it. */
  restoreBackup(id: number) {
    return request<BackupRecord>(`/api/v1/backups/${id}/restore`, {
      method: "POST",
    })
  },
  me() {
    return request<MeOut>("/api/v1/auth/me")
  },
  logout() {
    return request<undefined>("/api/v1/auth/logout", { method: "POST" })
  },
  users() {
    return request<UserOut[]>("/api/v1/users")
  },
  createUser(payload: UserCreate) {
    return request<UserOut>("/api/v1/users", {
      method: "POST",
      body: JSON.stringify(payload),
    })
  },
  deleteUser(id: number) {
    return request<undefined>(`/api/v1/users/${id}`, { method: "DELETE" })
  },
  products(params: ProductFilters = {}) {
    // `page_size=0` is the canonical "show all" — the backend caps it at
    // SHOW_ALL_MAX. Never rewrite it client-side: the route rejects explicit
    // sizes above 500, so sending 3000 would 422 and empty the table.
    return request<ProductPage>(`/api/v1/products${buildProductParams(params)}`)
  },
  /** Excel download URL — pass to `downloadFile`; never to `request`. */
  productExportUrl(
    params: ProductFilters = {},
    options: ProductExportOptions = {}
  ) {
    return `/api/v1/exports/products.xlsx${buildProductExportParams(params, options)}`
  },
  /** Excel download URL for competitor links; product filters narrow the rows. */
  competitorListingsExportUrl(
    params: ProductFilters = {},
    filters: CompetitorExportFilters = {}
  ) {
    return `/api/v1/exports/competitor-listings.xlsx${buildCompetitorListingsExportParams(params, filters)}`
  },
  updateProductPriceBounds(id: number, payload: ProductPriceBoundsUpdate) {
    return request<ProductOut>(`/api/v1/products/${id}/price-bounds`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    })
  },
  setPricingMode(id: number, pricingMode: PricingMode) {
    return request<ProductOut>(`/api/v1/products/${id}/pricing-mode`, {
      method: "PATCH",
      body: JSON.stringify({ pricing_mode: pricingMode }),
    })
  },
  setProductPin(id: number, payload: ProductPinUpdate) {
    return request<ProductOut>(`/api/v1/products/${id}/pin`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    })
  },
  competitorListings(productId: number) {
    return request<CompetitorListing[]>(
      `/api/v1/products/${productId}/competitors`
    )
  },
  createCompetitorListing(
    productId: number,
    store: CompetitorStore,
    url: string
  ) {
    return request<CompetitorListing>(
      `/api/v1/products/${productId}/competitors`,
      { method: "POST", body: JSON.stringify({ store, url }) }
    )
  },
  updateCompetitorListing(
    id: number,
    patch: Partial<
      Pick<
        CompetitorListing,
        | "store"
        | "url"
        | "size_label"
        | "is_active"
        | "manual_price"
        | "manual_currency"
        | "manual_in_stock"
      >
    >
  ) {
    return request<CompetitorListing>(`/api/v1/competitors/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    })
  },
  deleteCompetitorListing(id: number) {
    return request<undefined>(`/api/v1/competitors/${id}`, { method: "DELETE" })
  },
  checkCompetitorListing(id: number) {
    return request<CompetitorListing>(
      `/api/v1/competitors/${id}/check`,
      { method: "POST" },
      COMPETITOR_CHECK_TIMEOUT_MS
    )
  },
  checkAllCompetitorListings(productId: number) {
    return request<CompetitorListing[]>(
      `/api/v1/products/${productId}/competitors/check`,
      { method: "POST" },
      COMPETITOR_CHECK_TIMEOUT_MS
    )
  },
  categories() {
    return request<CategoryOut[]>("/api/v1/categories")
  },
  saleTypes() {
    return request<SaleTypeOut[]>("/api/v1/sale-types")
  },
  updateSaleType(id: number, patch: SaleTypeUpdate) {
    return request<SaleTypeOut>(`/api/v1/sale-types/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    })
  },
  createCategory(name: string) {
    return request<CategoryOut>("/api/v1/categories", {
      method: "POST",
      body: JSON.stringify({ name }),
    })
  },
  deleteCategory(id: number) {
    return request<undefined>(`/api/v1/categories/${id}`, { method: "DELETE" })
  },
  productsSummary(threshold: number) {
    return request<InventorySummary>(
      `/api/v1/products/summary?threshold=${threshold}`
    )
  },
  dashboardOverview(threshold: number) {
    return request<DashboardOverview>(
      `/api/v1/dashboard/overview?threshold=${threshold}`
    )
  },
  /** Single-call dashboard payload — overview + gaps + catalog. */
  dashboardSummary(threshold: number, gapLimit = 8) {
    return request<DashboardSummary>(
      `/api/v1/dashboard/summary?threshold=${threshold}&gap_limit=${gapLimit}`
    )
  },
  dashboardGaps(limit = 8) {
    return request<CompetitorGap[]>(
      `/api/v1/dashboard/competitor-gaps?limit=${limit}`
    )
  },
  dashboardCatalogBreakdown() {
    return request<CatalogSection[]>("/api/v1/dashboard/catalog-breakdown")
  },
  /** Sale/purchase totals, daily trend, and category shares for one window. */
  dashboardActivity(
    period: CardexPeriodKey,
    range?: { from: string; to: string },
    signal?: AbortSignal
  ) {
    const params = new URLSearchParams({ period })
    if (period === "custom" && range) {
      params.set("from_date", range.from)
      params.set("to_date", range.to)
    }
    return request<DashboardActivity>(
      `/api/v1/dashboard/activity?${params.toString()}`,
      { signal }
    )
  },
  /** Sales or purchase report for one window, filter, and view. */
  report(kind: ReportKind, filters: ReportFilters = {}, signal?: AbortSignal) {
    return request<ReportOut>(
      `/api/v1/reports/${kind}${reportQuery(filters)}`,
      {
        signal,
      }
    )
  },
  /** Excel download URL — pass to `downloadFile`; never to `request`. */
  reportExportUrl(kind: ReportKind, filters: ReportFilters = {}) {
    return `/api/v1/exports/reports/${kind}.xlsx${reportQuery(filters)}`
  },
  productGroups() {
    return request<string[]>("/api/v1/products/groups")
  },
  parsinaStatus() {
    return request<SyncStatus>("/api/v1/integrations/parsina/status")
  },
  parsinaSync() {
    return request<SyncRun>("/api/v1/integrations/parsina/sync", {
      method: "POST",
    })
  },
  parsinaConnection() {
    return request<ParsinaConnectionOut>(
      "/api/v1/integrations/parsina/connection"
    )
  },
  /** Parsina purchase/sale history for one product and one time window. */
  productCardex(
    productId: number,
    period: CardexPeriodKey,
    range?: { from: string; to: string },
    signal?: AbortSignal
  ) {
    const params = new URLSearchParams({ period })
    if (period === "custom" && range) {
      params.set("from_date", range.from)
      params.set("to_date", range.to)
    }
    return request<ProductCardex>(
      `/api/v1/products/${productId}/cardex?${params.toString()}`,
      { signal }
    )
  },
  updateParsinaConnection(payload: ParsinaConnectionUpdate) {
    return request<ParsinaConnectionOut>(
      "/api/v1/integrations/parsina/connection",
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    )
  },
  /** Cancellable status read — used by the sync poller's unmount cleanup. */
  parsinaStatusSignal(signal: AbortSignal) {
    return statusRequest<SyncStatus>(
      "/api/v1/integrations/parsina/status",
      signal
    )
  },
  competitorStatus() {
    return request<CompetitorSyncStatus>(
      "/api/v1/integrations/competitors/status"
    )
  },
  competitorSync() {
    return request<SyncRun>("/api/v1/integrations/competitors/sync", {
      method: "POST",
    })
  },
  /** Cancellable status read — used by the sync poller's unmount cleanup. */
  competitorStatusSignal(signal: AbortSignal) {
    return statusRequest<CompetitorSyncStatus>(
      "/api/v1/integrations/competitors/status",
      signal
    )
  },
}

/** Shared cancellable GET — both sync pollers pass their unmount signal here. */
function statusRequest<T>(path: string, signal: AbortSignal): Promise<T> {
  return request<T>(path, { signal })
}

/** Report filters → the shared query string for the page and Excel export. */
function reportQuery(filters: ReportFilters): string {
  const params = new URLSearchParams({ period: filters.period ?? "30_days" })
  if (filters.period === "custom" && filters.from_date && filters.to_date) {
    params.set("from_date", filters.from_date)
    params.set("to_date", filters.to_date)
  }
  if (filters.sale_type_id !== undefined) {
    params.set("sale_type_id", String(filters.sale_type_id))
  }
  if (filters.top_group) params.set("top_group", filters.top_group)
  const q = filters.q?.trim()
  if (q) params.set("q", q)
  if (filters.view) params.set("view", filters.view)
  return `?${params.toString()}`
}
