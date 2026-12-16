import Link from "next/link"
import { Package, PackageX, TriangleAlert } from "lucide-react"

import { Card, CardContent } from "@workspace/ui/primitives/card"
import { PersianNumber } from "@workspace/ui/persian/persian-number"
import { cn } from "@workspace/ui/lib/utils"

import type { DashboardOverview } from "@/lib/api"

type DashboardKpisProps = {
  overview: DashboardOverview
  threshold: number
}

const LINK_CARD_CLASS =
  "block rounded-2xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"

function KpiCard({
  className,
  children,
}: {
  className?: string
  children: React.ReactNode
}) {
  return (
    <Card
      className={cn(
        "h-full transition-[border-color,box-shadow] hover:border-foreground/25 hover:shadow-sm",
        className
      )}
    >
      <CardContent className="flex h-full flex-col gap-1.5 px-4 py-3.5 sm:px-5 sm:py-4">
        {children}
      </CardContent>
    </Card>
  )
}

function KpiLabel({
  icon,
  children,
}: {
  icon: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
      {icon}
      {children}
    </p>
  )
}

export function DashboardKpis({ overview, threshold }: DashboardKpisProps) {
  return (
    <div className="grid grid-cols-2 gap-2.5 sm:gap-4 lg:grid-cols-3">
      <Link
        href="/products"
        className={LINK_CARD_CLASS}
        aria-label="مشاهده همه محصولات"
      >
        <KpiCard>
          <KpiLabel icon={<Package className="size-4" aria-hidden="true" />}>
            کل کالا‌ها
          </KpiLabel>
          <p className="text-xl font-bold sm:text-2xl">
            <PersianNumber value={overview.total} />
          </p>
          <p className="text-xs text-muted-foreground">قلم کالای فعال</p>
        </KpiCard>
      </Link>

      <Link
        href="/products?stock=low"
        className={LINK_CARD_CLASS}
        aria-label="مشاهده محصولات با موجودی کم"
      >
        <KpiCard>
          <KpiLabel
            icon={<TriangleAlert className="size-4" aria-hidden="true" />}
          >
            موجودی کم
          </KpiLabel>
          <p className="text-xl font-bold sm:text-2xl">
            <PersianNumber value={overview.low} />
          </p>
          <p className="text-xs text-muted-foreground">
            آستانه: <PersianNumber value={threshold} /> قلم
          </p>
        </KpiCard>
      </Link>

      <Link
        href="/products?stock=out"
        className={LINK_CARD_CLASS}
        aria-label="مشاهده محصولات ناموجود"
      >
        <KpiCard>
          <KpiLabel icon={<PackageX className="size-4" aria-hidden="true" />}>
            ناموجود
          </KpiLabel>
          <p className="text-xl font-bold sm:text-2xl">
            <PersianNumber value={overview.out} />
          </p>
          <p className="text-xs text-muted-foreground">موجودی صفر</p>
        </KpiCard>
      </Link>
    </div>
  )
}
