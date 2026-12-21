/* Shared OpenAPI-derived boundary types for the Charsooq API.
   No fetch logic here — see api.ts (client) and api-params.ts (query builder). */

export interface CategoryOut {
  id: number
  name: string
  created_at: string
}

/** Parsina sale type (نوع فروش) with Charsooq's local plan terms. */
export interface SaleTypeOut {
  id: number
  code: number | null
  title: string
  /** Prepayment as a percent of the invoice; null when not set. */
  prepayment_percent: number | null
  /** Number of installments; null when not set. */
  installment_count: number | null
  is_active: boolean
  /** Admin note shown with the plan; null when empty. */
  description: string | null
}

/** Local installment terms for one sale type; omitted fields stay unchanged. */
export interface SaleTypeUpdate {
  prepayment_percent?: number | null
  installment_count?: number | null
  is_active?: boolean
  description?: string | null
}

export type ProductSort =
  | "category"
  | "alphabetical"
  | "newest"
  | "cheapest"
  | "most_expensive"

/** Which competitor source drives this product's suggested price. */
export type PricingMode = "exact_competitor" | "similar_product"

export interface ProductOut {
  id: number
  external_id: number | null
  name: string
  /** True when an active competitor link has a fresh price (any store). */
  has_competitor_price: boolean
  /** Per-product selector; independent of the catalog top group. */
  pricing_mode: PricingMode
  /** True when the owner pinned this product for later revisits. */
  pinned: boolean
  sku: string
  /** Unit price in Toman, already including the value-added tax. */
  price: number
  /** Unit price in Toman before the value-added tax. */
  price_without_vat: number
  /** Value-added tax percent; 0 when the product carries none. */
  vat_percent: number
  stock: number
  main_group_name: string | null
  top_group: TopGroup | null
  sub_group_name: string | null
  unit_name: string | null
  /** Parsina sale type the stored price belongs to; null without a filter. */
  sale_type_id: number | null
  is_active: boolean
  category: CategoryOut | null
  synced_at: string | null
  competitor_prices: CompetitorPrice[]
  allowed_decrease_percent: number | null
  allowed_increase_percent: number | null
  created_at: string
}

export interface ProductPage {
  items: ProductOut[]
  total: number
  page: number
  page_size: number
}

export type CompetitorStore =
  | "digikala"
  | "technolife"
  | "sofa"
  | "digifresh"
  | "other"
export type CompetitorCurrency = "IRR" | "IRT"
export type CompetitorStatus =
  | "pending"
  | "success"
  | "not_found"
  | "unavailable"
  | "blocked"
  | "failed"
  | "manual"

export interface CompetitorSizeOption {
  /** Size label exactly as shown on the DigiFresh page. */
  label: string
  /** Toman price of this size at the last check. */
  price: number
  selected: boolean
}

export interface CompetitorListing {
  id: number
  product_id: number
  store: CompetitorStore
  url: string
  /** DigiFresh only: the carpet size this link tracks. */
  size_label: string | null
  /** DigiFresh only: the page's size options at the last check. */
  size_options: CompetitorSizeOption[]
  is_active: boolean
  status: CompetitorStatus
  fetched_price: number | null
  fetched_currency: CompetitorCurrency | null
  fetched_in_stock: boolean | null
  manual_price: number | null
  manual_currency: CompetitorCurrency | null
  manual_in_stock: boolean | null
  effective_price: number | null
  effective_currency: CompetitorCurrency | null
  effective_in_stock: boolean | null
  price_is_fresh: boolean
  last_checked_at: string | null
  last_success_at: string | null
  manual_updated_at: string | null
  last_error: string | null
  price_change_percent: number | null
  previous_price: number | null
  previous_currency: CompetitorCurrency | null
  previous_observed_at: string | null
  created_at: string
  updated_at: string
}

export interface CompetitorPrice {
  id: number
  store: CompetitorStore
  url: string
  status: CompetitorStatus
  price: number | null
  currency: CompetitorCurrency | null
  in_stock: boolean | null
  is_fresh: boolean
  is_manual: boolean
  last_checked_at: string | null
  price_change_percent: number | null
  previous_price: number | null
  previous_currency: CompetitorCurrency | null
  previous_observed_at: string | null
}

export interface InventorySummary {
  total: number
  in_stock: number
  low: number
  out: number
  stock_value: number
}

export interface DashboardGroup {
  name: string
  count: number
  stock_value: number
}

export interface DashboardOverview extends InventorySummary {
  competitor_coverage: number
  /** Exact-competitor products whose fresh price gap reaches the cutoff. */
  price_alerts: number
  /** Configured price-alert cutoff, in percent. */
  price_alert_percent: number
  /** Active products compared directly with a competitor — coverage denominator. */
  appliance_total: number
  groups: DashboardGroup[]
}

export interface CompetitorGap {
  product_id: number
  name: string
  our_price: number
  competitor_price: number
  competitor_store: CompetitorStore
  diff_percent: number
}

export interface CatalogBrand {
  group_name: string
  brand: string
  count: number
  stock_value: number
}

export interface CatalogSection {
  top_group: string
  items: number
  group_count: number
  brand_count: number
  stock_value: number
  brands: CatalogBrand[]
}

/** Aggregated dashboard payload — one fetch instead of three. */
export interface DashboardSummary {
  overview: DashboardOverview
  gaps: CompetitorGap[]
  catalog: CatalogSection[]
}

export interface ActivityPoint {
  date: string
  /** Sale amount that day, in Toman. */
  sale: number
  /** Purchase amount that day, in Toman. */
  purchase: number
}

export interface ActivityCategory {
  top_group: string
  amount: number
  percent: number
}

/** Sale/purchase activity for the dashboard period. */
export interface DashboardActivity {
  period: CardexPeriodKey
  from_date: string
  to_date: string
  periods: CardexPeriod[]
  configured: boolean
  sale_total: number
  purchase_total: number
  series: ActivityPoint[]
  categories: ActivityCategory[]
  categories_partial: boolean
}

export interface SyncStatus {
  configured: boolean
  /** Live Parsina API, dev-database simulation, or local CSV fixture. */
  source: "parsina" | "csv" | "dev"
  running: boolean
  running_since: string | null
  last_attempt_at: string | null
  last_success_at: string | null
  last_error: string | null
  last_processed: number
  last_created: number
  last_updated: number
  last_deactivated: number
  last_skipped: number
  interval_minutes: number
}

/** Accepted trigger; counters arrive through SyncStatus polling. */
export interface SyncRun {
  status: "running"
  message: string | null
}

export interface ParsinaConnectionOut {
  base_url: string
  username: string
  org_id: number | null
  fiscal_year: number | null
  password_set: boolean
  configured: boolean
  source: string
}

export interface ParsinaConnectionUpdate {
  base_url?: string | null
  username?: string | null
  password?: string | null
  org_id?: number | null
  fiscal_year?: number | null
}

/** Management-only AI connection settings. The API key is never returned. */
export interface AISettings {
  base_url: string
  model_id: string
  product_system_prompt: string
  dashboard_system_prompt: string
  report_system_prompt: string
  purchase_report_system_prompt: string
  assistant_system_prompt: string
  api_key_set: boolean
  configured: boolean
}

export interface AISettingsUpdate {
  base_url?: string
  /** Empty string keeps the stored key. */
  api_key?: string | null
  model_id?: string
  /** Empty string restores the built-in default prompt. */
  product_system_prompt?: string
  dashboard_system_prompt?: string
  report_system_prompt?: string
  purchase_report_system_prompt?: string
  assistant_system_prompt?: string
}

export interface AITestResult {
  model: string
  reply: string
  latency_ms: number
}

/** Terminal metadata of one streamed AI reply (text arrives as deltas). */
export interface AIStreamDone {
  model: string
  latency_ms: number
  /** Set when the completed report was saved server-side. */
  generated_at?: string
}

/** One message in the panel assistant conversation. */
export interface AssistantChatMessage {
  role: "user" | "assistant"
  content: string
}

export type AssistantSavedMessageStatus = "done" | "stopped"

export interface AssistantSavedMessageInput {
  role: "user" | "assistant"
  content: string
  status?: AssistantSavedMessageStatus
  model_id?: string | null
}

export interface AssistantConversationCreate {
  title?: string
  messages: AssistantSavedMessageInput[]
}

export interface AssistantConversationItem {
  id: number
  title: string
  model_id: string | null
  message_count: number
  created_at: string
  updated_at: string
}

export interface AssistantMessage {
  id: number
  role: "user" | "assistant"
  content: string
  status: AssistantSavedMessageStatus
  model_id: string | null
  created_at: string
}

export interface AssistantConversation extends AssistantConversationItem {
  messages: AssistantMessage[]
}

/** Last complete AI report saved for one product. */
export interface ProductAnalysisReport {
  product_id: number
  content: string
  model_id: string
  generated_at: string
}

/** Last complete AI report saved for one dashboard or report-filter context. */
export interface AnalysisReport {
  content: string
  model_id: string
  generated_at: string
}

/** Analysis section whose named history snapshots are listed. */
export type AnalysisHistoryScope =
  | "dashboard"
  | "report:sale"
  | "report:purchase"

/** One named analysis snapshot in the history list (without its text). */
export interface AnalysisHistoryItem {
  id: number
  scope: AnalysisHistoryScope
  name: string
  model_id: string
  generated_at: string
  created_at: string
}

/** One named analysis snapshot with its full AI text. */
export interface AnalysisHistoryEntry extends AnalysisHistoryItem {
  content: string
}

export interface AnalysisHistoryCreate {
  scope: AnalysisHistoryScope
  name: string
  content: string
  model_id: string
  generated_at?: string
}

export type CardexPeriodKey =
  | "today"
  | "3_days"
  | "7_days"
  | "30_days"
  | "custom"

export interface CardexPeriod {
  key: CardexPeriodKey
  label: string
  from_date: string
  to_date: string
}

export interface CardexEntry {
  kind: "sale" | "purchase"
  invoice_id: number
  invoice_number: number | null
  invoice_date: string | null
  counterparty: string | null
  quantity: number
  net_price: number
  is_cancelled: boolean
  is_confirmed: boolean
  is_checkedout: boolean
}

export interface CardexSummary {
  purchase_quantity: number
  purchase_amount: number
  sale_quantity: number
  sale_amount: number
}

export interface ProductCardex {
  product_id: number
  sku: string
  period: CardexPeriodKey
  from_date: string
  to_date: string
  periods: CardexPeriod[]
  summary: CardexSummary
  entries: CardexEntry[]
  configured: boolean
  pricing_mode: PricingMode | null
}

export type ReportKind = "sale" | "purchase"
export type ReportView = "invoice" | "product"

export interface ReportLine {
  good_id: number | null
  sku: string | null
  name: string
  quantity: number
  amount: number
}

export interface ReportInvoice {
  id: number
  number: number | null
  date: string | null
  counterparty: string | null
  sale_type_id: number | null
  sale_type_title: string | null
  quantity: number
  amount: number
  lines: ReportLine[]
}

export interface ReportProduct {
  good_id: number | null
  sku: string | null
  name: string
  quantity: number
  amount: number
  invoice_count: number
  share_percent: number
}

export interface ReportSaleType {
  id: number
  title: string
}

export interface ReportBreakdownRow {
  category: string
  model: string
  amount: number
}

export interface ReportTotals {
  amount: number
  quantity: number
  invoice_count: number
  product_count: number
}

/** One sales or purchase invoice report page. */
export interface ReportOut {
  kind: ReportKind
  view: ReportView
  period: CardexPeriodKey
  from_date: string
  to_date: string
  periods: CardexPeriod[]
  configured: boolean
  /** True when the invoice-detail scan hit its cap. */
  partial: boolean
  sale_types: ReportSaleType[]
  totals: ReportTotals
  invoices: ReportInvoice[]
  products: ReportProduct[]
  /** Scanned line amounts split by catalog category and sale/purchase model. */
  breakdown: ReportBreakdownRow[]
}

/** Filters shared by the report page, export, and AI analysis. */
export interface ReportFilters {
  period?: CardexPeriodKey
  from_date?: string
  to_date?: string
  sale_type_id?: number
  top_group?: TopGroup
  q?: string
  view?: ReportView
}

/** Window shared by the dashboard activity chart and its AI analysis. */
export interface DashboardAnalysisFilters {
  period: CardexPeriodKey
  from_date?: string
  to_date?: string
}

export interface CompetitorSyncStatus {
  running: boolean
  running_since: string | null
  last_attempt_at: string | null
  last_success_at: string | null
  last_error: string | null
  last_checked: number
  last_updated: number
  last_failed: number
  last_skipped: number
  running_total: number | null
  running_done: number | null
  running_updated: number | null
  running_failed: number | null
  running_blocked: number | null
  last_blocked: number
  last_partial: boolean
}

export interface ApiError {
  error: {
    code: string
    message: string
    details?: Record<string, string[]>
  }
}

export type UserRole = "owner" | "admin" | "viewer"
/** Roles the panel may assign; the owner comes from the environment. */
export type AssignableRole = Exclude<UserRole, "owner">

export interface MeOut {
  id: number
  username: string
  role: UserRole
}

export interface UserOut {
  id: number
  username: string
  role: UserRole
  created_at: string
}

export interface UserCreate {
  username: string
  password: string
  role: AssignableRole
}

export type ProductTableColumn =
  | "row"
  | "name"
  | "sku"
  | "category"
  | "brand"
  | "unit"
  | "price"
  | "competitor_price"
  | "price_diff"
  | "suggested_price"
  | "suggested_price_change"
  | "stock"

export interface SettingsOut {
  low_stock_threshold: number
  default_page_size: number
  sync_interval_minutes: number
  competitor_sync_interval_minutes: number
  competitor_price_alert_percent: number
  suggested_price_formulas: SuggestedPriceFormula[]
  product_table_columns: ProductTableColumn[]
}

export interface BackupSettings {
  enabled: boolean
  interval_minutes: number
  retention_days: number
  verification_method: string
  tools_available: boolean
  storage_ready: boolean
}

export interface BackupSettingsUpdate {
  enabled?: boolean
  interval_minutes?: number
}

export type BackupStatus = "queued" | "running" | "completed" | "failed"
export type BackupVerification = "pending" | "verified" | "failed"
export type BackupKind = "scheduled" | "operator" | "uploaded" | "pre_restore"
export type RestoreStatus = "queued" | "running" | "completed" | "failed"

export interface BackupRecord {
  id: number
  created_at: string
  finished_at: string | null
  status: BackupStatus
  kind: BackupKind
  size_bytes: number | null
  sha256: string | null
  verification: BackupVerification
  verification_method: string | null
  source_revision: string | null
  storage_ref: string | null
  retention_expires_at: string | null
  pruned_at: string | null
  error_code: string | null
  downloadable: boolean
  restore_status: RestoreStatus | null
  restore_started_at: string | null
  restore_finished_at: string | null
  restore_error_code: string | null
  restored_at: string | null
}

export type TopGroup = "کالای دیجیتال" | "لوازم خانگی" | "فرش" | "مبلمان"

export interface SuggestedPriceFormula {
  top_group: TopGroup
  /**
   * Share applied to the source: competitor price for لوازم خانگی/کالای
   * دیجیتال, daily price change for مبلمان/فرش. Always 0–1.
   */
  weight: number
}

export interface SettingsUpdate {
  low_stock_threshold?: number
  default_page_size?: number
  sync_interval_minutes?: number
  competitor_sync_interval_minutes?: number
  competitor_price_alert_percent?: number
  suggested_price_formulas?: SuggestedPriceFormula[]
  product_table_columns?: ProductTableColumn[]
}

export interface ProductFilters {
  q?: string
  category_id?: number
  top_group?: TopGroup | readonly TopGroup[]
  main_group?: string
  min_price?: number
  max_price?: number
  competitor_store?: CompetitorStore
  pricing_mode?: PricingMode
  pinned?: boolean
  min_competitor_price?: number
  max_competitor_price?: number
  min_stock?: number
  max_stock?: number
  in_stock?: boolean
  /** Only products in the dashboard competitor price alert. */
  price_alert?: boolean
  sort?: ProductSort
  page?: number
  page_size?: number
}

/** `null` disables that side of the suggested-price clamp. */
export interface ProductPriceBoundsUpdate {
  allowed_decrease_percent: number | null
  allowed_increase_percent: number | null
}

export interface ProductPinUpdate {
  pinned: boolean
}
