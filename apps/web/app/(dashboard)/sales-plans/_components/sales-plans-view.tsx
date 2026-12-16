"use client"

import { useCallback, useEffect, useState } from "react"
import { useRouter } from "next/navigation"
import { ClipboardList, Pencil } from "lucide-react"

import { Badge } from "@workspace/ui/primitives/badge"
import { Button } from "@workspace/ui/primitives/button"
import { Input } from "@workspace/ui/primitives/input"
import {
  ResponsiveDialog,
  ResponsiveDialogContent,
  ResponsiveDialogDescription,
  ResponsiveDialogFooter,
  ResponsiveDialogHeader,
  ResponsiveDialogTitle,
} from "@workspace/ui/primitives/responsive-dialog"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/primitives/select"
import { Skeleton } from "@workspace/ui/primitives/skeleton"
import { toast } from "@workspace/ui/primitives/sonner"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@workspace/ui/primitives/table"
import { Textarea } from "@workspace/ui/primitives/textarea"
import { toLatinDigits, toPersianDigits } from "@workspace/ui/lib/number"
import { EmptyState, ErrorState } from "@workspace/ui/feedback/state"

import { api, ApiRequestError, type SaleTypeOut } from "@/lib/api"

function errorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) return error.message
  return "خطایی رخ داد. لطفاً دوباره تلاش کنید."
}

/** Blank means "not set"; the input accepts Persian digits too. */
function parseOptionalInteger(raw: string): number | null | "invalid" {
  const value = toLatinDigits(raw.trim())
  if (value === "") return null
  if (!/^\d+$/.test(value)) return "invalid"
  return Number(value)
}

function percentLabel(value: number | null): string {
  return value === null ? "—" : `${toPersianDigits(value)}٪`
}

function countLabel(value: number | null): string {
  return value === null ? "—" : toPersianDigits(value)
}

export function SalesPlansView({ canManage }: { canManage: boolean }) {
  const router = useRouter()
  const [plans, setPlans] = useState<SaleTypeOut[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [editing, setEditing] = useState<SaleTypeOut | null>(null)
  const [prepayment, setPrepayment] = useState("")
  const [installments, setInstallments] = useState("")
  const [status, setStatus] = useState<"active" | "inactive">("active")
  const [description, setDescription] = useState("")
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setPlans(await api.saleTypes())
      setLoadError(null)
    } catch (error) {
      setLoadError(errorMessage(error))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  function openEditor(plan: SaleTypeOut) {
    setEditing(plan)
    setPrepayment(plan.prepayment_percent?.toString() ?? "")
    setInstallments(plan.installment_count?.toString() ?? "")
    setStatus(plan.is_active ? "active" : "inactive")
    setDescription(plan.description ?? "")
  }

  function handleOpenChange(open: boolean) {
    // Keep the dialog open while the save request is in flight.
    if (!open && saving) return
    if (!open) setEditing(null)
  }

  async function save(event: React.FormEvent) {
    event.preventDefault()
    if (editing === null || saving) return

    const prepaymentValue = parseOptionalInteger(prepayment)
    if (
      prepaymentValue === "invalid" ||
      (prepaymentValue !== null && prepaymentValue > 100)
    ) {
      toast.error("درصد پیش‌پرداخت باید عددی بین ۰ تا ۱۰۰ باشد.")
      return
    }
    const installmentValue = parseOptionalInteger(installments)
    if (
      installmentValue === "invalid" ||
      (installmentValue !== null && installmentValue > 120)
    ) {
      toast.error("تعداد اقساط باید عددی بین ۰ تا ۱۲۰ باشد.")
      return
    }

    setSaving(true)
    try {
      const updated = await api.updateSaleType(editing.id, {
        prepayment_percent: prepaymentValue,
        installment_count: installmentValue,
        is_active: status === "active",
        description: description.trim() === "" ? null : description.trim(),
      })
      setPlans((current) =>
        (current ?? []).map((item) => (item.id === updated.id ? updated : item))
      )
      setEditing(null)
      toast.success(`شرایط طرح «${toPersianDigits(updated.title)}» ذخیره شد.`)
    } catch (error) {
      toast.error(errorMessage(error))
    } finally {
      setSaving(false)
    }
  }

  if (loading) return <Skeleton className="h-64 w-full rounded-2xl" />
  if (loadError)
    return (
      <ErrorState
        title="دریافت طرح‌های فروش ناموفق بود"
        hint={loadError}
        action={<Button onClick={() => void load()}>تلاش دوباره</Button>}
      />
    )
  if (!plans || plans.length === 0)
    return (
      <EmptyState
        icon={<ClipboardList className="size-7" aria-hidden="true" />}
        title="طرحی ثبت نشده است"
        hint="طرح‌های فروش همراه با همگام‌سازی کاتالوگ از پارسینا دریافت می‌شوند."
      />
    )

  return (
    <>
      <ul className="flex flex-col gap-2.5 md:hidden">
        {plans.map((plan) => (
          <li
            key={plan.id}
            tabIndex={0}
            aria-label={`مشاهده گزارش فروش ${plan.title}`}
            className="flex cursor-pointer flex-col gap-3 rounded-2xl border border-border bg-card p-3 transition-colors hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:p-4"
            onClick={() =>
              router.push(`/reports/sales?sale_type_id=${plan.id}`)
            }
            onKeyDown={(event) => {
              // A focused edit button handles its own Enter/Space.
              if (event.target !== event.currentTarget) return
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault()
                router.push(`/reports/sales?sale_type_id=${plan.id}`)
              }
            }}
          >
            <div className="flex items-start gap-2">
              <span className="min-w-0 flex-1 pt-1 text-sm font-semibold">
                {toPersianDigits(plan.title)}
              </span>
              <Badge
                variant={plan.is_active ? "success" : "secondary"}
                className="mt-1 shrink-0"
              >
                {plan.is_active ? "فعال" : "غیرفعال"}
              </Badge>
              {canManage ? (
                <Button
                  variant="ghost"
                  size="icon-sm"
                  className="-me-1 -mt-1 shrink-0"
                  aria-label={`ویرایش طرح ${plan.title}`}
                  onClick={(event) => {
                    event.stopPropagation()
                    openEditor(plan)
                  }}
                >
                  <Pencil className="size-3.5" aria-hidden="true" />
                </Button>
              ) : null}
            </div>
            <dl className="grid grid-cols-2 gap-2">
              <div className="flex flex-col gap-0.5 rounded-xl bg-muted/40 px-3 py-2">
                <dt className="text-[11px] text-muted-foreground">پیش‌پرداخت</dt>
                <dd className="text-sm font-medium">
                  {percentLabel(plan.prepayment_percent)}
                </dd>
              </div>
              <div className="flex flex-col gap-0.5 rounded-xl bg-muted/40 px-3 py-2">
                <dt className="text-[11px] text-muted-foreground">
                  تعداد اقساط
                </dt>
                <dd className="text-sm font-medium">
                  {countLabel(plan.installment_count)}
                </dd>
              </div>
            </dl>
          </li>
        ))}
      </ul>

      <div className="hidden md:block">
        <Table aria-rowcount={plans.length + 1}>
          <TableHeader>
            <TableRow>
              <TableHead>نام طرح</TableHead>
              <TableHead>پیش‌پرداخت</TableHead>
              <TableHead>تعداد اقساط</TableHead>
              <TableHead>وضعیت</TableHead>
              {canManage ? (
                <TableHead className="w-24">عملیات</TableHead>
              ) : null}
            </TableRow>
          </TableHeader>
          <TableBody>
            {plans.map((plan, index) => (
              <TableRow
                key={plan.id}
                tabIndex={0}
                aria-rowindex={index + 2}
                aria-label={`مشاهده گزارش فروش ${plan.title}`}
                className="cursor-pointer focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                onClick={() =>
                  router.push(`/reports/sales?sale_type_id=${plan.id}`)
                }
                onKeyDown={(event) => {
                  // A focused edit button handles its own Enter/Space.
                  if (event.target !== event.currentTarget) return
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault()
                    router.push(`/reports/sales?sale_type_id=${plan.id}`)
                  }
                }}
              >
                <TableCell className="font-medium">
                  {toPersianDigits(plan.title)}
                </TableCell>
                <TableCell>{percentLabel(plan.prepayment_percent)}</TableCell>
                <TableCell>{countLabel(plan.installment_count)}</TableCell>
                <TableCell>
                  <Badge variant={plan.is_active ? "success" : "secondary"}>
                    {plan.is_active ? "فعال" : "غیرفعال"}
                  </Badge>
                </TableCell>
                {canManage ? (
                  <TableCell>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={(event) => {
                        event.stopPropagation()
                        openEditor(plan)
                      }}
                    >
                      <Pencil className="size-3.5" aria-hidden="true" />
                      ویرایش
                    </Button>
                  </TableCell>
                ) : null}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      <ResponsiveDialog open={editing !== null} onOpenChange={handleOpenChange}>
        <ResponsiveDialogContent
          aria-label="ویرایش طرح فروش"
          className="no-scrollbar max-h-[92dvh] overflow-y-auto overscroll-contain rounded-t-2xl pb-[calc(1rem+env(safe-area-inset-bottom))] md:max-h-[90dvh] md:rounded-2xl md:pb-6"
        >
          <form onSubmit={save} className="grid gap-4">
            <ResponsiveDialogHeader>
              <ResponsiveDialogTitle>
                ویرایش طرح «{editing ? toPersianDigits(editing.title) : ""}»
              </ResponsiveDialogTitle>
              <ResponsiveDialogDescription>
                شرایط اقساط این طرح هنگام ثبت فروش استفاده می‌شود.
              </ResponsiveDialogDescription>
            </ResponsiveDialogHeader>

            <label className="grid gap-1.5 text-sm">
              <span className="font-medium">درصد پیش‌پرداخت</span>
              {/* Display Persian digits; the state stays Latin for the API. */}
              <Input
                value={toPersianDigits(prepayment)}
                onChange={(event) =>
                  setPrepayment(toLatinDigits(event.target.value))
                }
                inputMode="numeric"
                placeholder="مثلاً ۳۰"
              />
              <span className="text-xs text-muted-foreground">
                درصدی از مبلغ فاکتور؛ خالی یعنی تعیین نشده.
              </span>
            </label>

            <label className="grid gap-1.5 text-sm">
              <span className="font-medium">تعداد اقساط</span>
              <Input
                value={toPersianDigits(installments)}
                onChange={(event) =>
                  setInstallments(toLatinDigits(event.target.value))
                }
                inputMode="numeric"
                placeholder="مثلاً ۶"
              />
              <span className="text-xs text-muted-foreground">
                خالی یعنی تعیین نشده.
              </span>
            </label>

            <div className="grid gap-1.5 text-sm">
              <span className="font-medium">وضعیت</span>
              <Select
                value={status}
                onValueChange={(value) =>
                  setStatus(value as "active" | "inactive")
                }
              >
                <SelectTrigger className="w-full" aria-label="وضعیت طرح">
                  <SelectValue>
                    {(value: string | null) =>
                      value === "inactive" ? "غیرفعال" : "فعال"
                    }
                  </SelectValue>
                </SelectTrigger>
                <SelectContent align="start">
                  <SelectItem value="active">فعال</SelectItem>
                  <SelectItem value="inactive">غیرفعال</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <label className="grid gap-1.5 text-sm">
              <span className="font-medium">توضیحات</span>
              <Textarea
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                rows={3}
                maxLength={1000}
                placeholder="توضیحات یا شرایط این طرح"
              />
            </label>

            <ResponsiveDialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={saving}
                className="h-11 w-full md:h-9 md:w-auto"
                onClick={() => setEditing(null)}
              >
                انصراف
              </Button>
              <Button
                type="submit"
                disabled={saving}
                aria-busy={saving}
                className="h-11 w-full md:h-9 md:w-auto"
              >
                ذخیره
              </Button>
            </ResponsiveDialogFooter>
          </form>
        </ResponsiveDialogContent>
      </ResponsiveDialog>
    </>
  )
}
