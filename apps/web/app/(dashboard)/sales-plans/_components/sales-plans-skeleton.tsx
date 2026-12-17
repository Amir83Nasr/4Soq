import { Skeleton } from "@workspace/ui/primitives/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@workspace/ui/primitives/table"

/** Mirrors the mobile card list and desktop table of the sales-plans view. */
export function SalesPlansSkeleton() {
  return (
    <div aria-label="در حال بارگذاری طرح‌های فروش">
      <ul className="flex flex-col gap-2.5 md:hidden">
        {Array.from({ length: 4 }, (_, i) => (
          <li
            key={i}
            className="flex flex-col gap-3 rounded-2xl border border-border bg-card p-3 sm:p-4"
          >
            <div className="flex items-center gap-2">
              <Skeleton className="h-5 flex-1" />
              <Skeleton className="h-5 w-14 rounded-full" />
            </div>
            <div className="grid grid-cols-2 gap-2">
              {Array.from({ length: 2 }, (_, j) => (
                <div
                  key={j}
                  className="flex flex-col gap-1 rounded-xl bg-muted/40 px-3 py-2"
                >
                  <Skeleton className="h-3 w-16" />
                  <Skeleton className="h-5 w-10" />
                </div>
              ))}
            </div>
          </li>
        ))}
      </ul>
      <div className="hidden md:block">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>نام طرح</TableHead>
              <TableHead>پیش‌پرداخت</TableHead>
              <TableHead>تعداد اقساط</TableHead>
              <TableHead>وضعیت</TableHead>
              <TableHead className="w-24">عملیات</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {Array.from({ length: 5 }, (_, i) => (
              <TableRow key={i}>
                <TableCell>
                  <Skeleton className="h-4 w-36" />
                </TableCell>
                <TableCell>
                  <Skeleton className="h-4 w-16" />
                </TableCell>
                <TableCell>
                  <Skeleton className="h-4 w-16" />
                </TableCell>
                <TableCell>
                  <Skeleton className="h-5 w-14 rounded-full" />
                </TableCell>
                <TableCell>
                  <Skeleton className="h-8 w-8 rounded-xl" />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  )
}
