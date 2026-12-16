import type { Metadata } from "next"
import Link from "next/link"
import { ChevronLeft, ShoppingCart, Truck, type LucideIcon } from "lucide-react"

import { PageHeader } from "@workspace/ui/layout/page-header"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/primitives/card"

export const metadata: Metadata = { title: "چهارسوق | گزارش‌ها" }

const REPORTS: {
  href: string
  title: string
  description: string
  icon: LucideIcon
}[] = [
  {
    href: "/reports/sales",
    title: "گزارش فروش",
    description:
      "مبلغ، تعداد اقلام و تنوع کالا، تفکیک بر اساس فاکتور و کالا، و فیلتر نوع فروش و دسته‌بندی",
    icon: ShoppingCart,
  },
  {
    href: "/reports/purchases",
    title: "گزارش خرید",
    description:
      "خرید ثبت‌شده در پارسینا، مبلغ، تعداد اقلام و تنوع کالا، تفکیک بر اساس فاکتور و کالا، و فیلتر دسته‌بندی",
    icon: Truck,
  },
]

export default function ReportsPage() {
  return (
    <div className="flex flex-1 flex-col gap-6">
      <PageHeader
        title="گزارش‌ها"
        subtitle="گزارش موردنظر را برای مشاهده و خروجی انتخاب کنید"
      />
      <div className="grid gap-4 sm:grid-cols-2">
        {REPORTS.map((report) => (
          <Link
            key={report.href}
            href={report.href}
            className="group rounded-2xl focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-1 focus-visible:outline-ring"
          >
            <Card className="h-full transition-colors group-hover:bg-muted/40">
              <CardHeader>
                <span
                  aria-hidden="true"
                  className="mb-2 flex size-10 items-center justify-center rounded-2xl bg-primary/10 text-primary"
                >
                  <report.icon className="size-5" />
                </span>
                <CardTitle>{report.title}</CardTitle>
                <CardDescription>{report.description}</CardDescription>
              </CardHeader>
              <CardContent>
                <span className="flex items-center gap-1 text-sm font-medium text-primary">
                  مشاهده گزارش
                  <ChevronLeft className="size-4" aria-hidden="true" />
                </span>
              </CardContent>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  )
}
