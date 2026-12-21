"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { usePathname } from "next/navigation"
import {
  Bot,
  ChartColumn,
  ChevronDown,
  ClipboardList,
  Database,
  LayoutDashboard,
  Package,
  PackageMinus,
  Palette,
  RefreshCw,
  Settings,
  Sigma,
  Sparkles,
  UsersRound,
  X,
  type LucideIcon,
} from "lucide-react"

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  useSidebar,
} from "@workspace/ui/primitives/sidebar"
import { Badge } from "@workspace/ui/primitives/badge"
import { Button } from "@workspace/ui/primitives/button"
import { LogoutMenuItem } from "@/components/auth/logout-menu-item"
import { useSession } from "@/components/auth/session-provider"
import { prefetchProducts } from "@/lib/products-store"
import { isOwner } from "@/lib/session"

type NavItem = {
  label: string
  icon: LucideIcon
  // Omitted until the module has a route; rendered as a "coming soon" entry.
  href?: string
  ownerOnly?: boolean
  // Hidden from read-only viewer accounts (AI generation is management-only).
  adminOnly?: boolean
  // Submenu entries turn the item into a collapsible group instead of a link.
  children?: {
    href: string
    label: string
    icon: LucideIcon
    ownerOnly?: boolean
  }[]
}

type NavGroup = {
  group: string
  items: NavItem[]
}

const NAV: NavGroup[] = [
  {
    group: "اصلی",
    items: [
      {
        href: "/dashboard",
        label: "داشبورد",
        icon: LayoutDashboard,
      },
      { href: "/products", label: "محصولات", icon: Package },
      { href: "/sales-plans", label: "پلن‌های فروش", icon: ClipboardList },
      { href: "/reports", label: "گزارش‌ها", icon: ChartColumn },
      {
        href: "/assistant",
        label: "دستیار هوشمند",
        icon: Bot,
        adminOnly: true,
      },
    ],
  },
  {
    group: "سیستم",
    items: [
      {
        label: "تنظیمات",
        icon: Settings,
        children: [
          { href: "/settings/sync", label: "همگام‌سازی", icon: RefreshCw },
          { href: "/settings/inventory", label: "انبار", icon: PackageMinus },
          { href: "/settings/appearance", label: "نمایش", icon: Palette },
          {
            href: "/settings/ai",
            label: "هوش مصنوعی",
            icon: Sparkles,
            ownerOnly: true,
          },
          { href: "/settings/pricing", label: "قیمت‌گذاری", icon: Sigma },
        ],
      },
      {
        href: "/backup",
        label: "پشتیبان‌گیری",
        icon: Database,
        ownerOnly: true,
      },
      { href: "/users", label: "کاربران", icon: UsersRound },
    ],
  },
]

function isLinkActive(href: string, pathname: string) {
  // Overview links stay exact so /settings does not light up on a subpage.
  return href === "/dashboard" || href === "/settings"
    ? pathname === href
    : pathname === href || pathname.startsWith(`${href}/`)
}

export function AppSidebar(props: React.ComponentProps<typeof Sidebar>) {
  const pathname = usePathname()
  const { isMobile, setOpenMobile } = useSidebar()
  const { canManage, role } = useSession()
  // Views that only make sense for the full-management role. Backup stays
  // owner-only even among management accounts, matching the page guard.
  const nav = (canManage ? NAV : NAV.filter((group) => group.group !== "سیستم"))
    .map((group) => ({
      ...group,
      items: group.items
        .filter((item) => !item.ownerOnly || isOwner(role))
        .filter((item) => !item.adminOnly || canManage)
        .map((item) =>
          item.children
            ? {
                ...item,
                children: item.children.filter(
                  (child) => !child.ownerOnly || isOwner(role)
                ),
              }
            : item
        )
        .filter((item) => !item.children || item.children.length > 0),
    }))
    .filter((group) => group.items.length > 0)

  const [settingsOpen, setSettingsOpen] = useState(
    pathname.startsWith("/settings")
  )

  // Deep links and breadcrumbs into a settings subpage reopen the group.
  useEffect(() => {
    if (pathname.startsWith("/settings")) setSettingsOpen(true)
  }, [pathname])

  const closeMobileSidebar = () => {
    if (isMobile) setOpenMobile(false)
  }

  // Warm the catalog on intent so the first visit is not a cold skeleton.
  // No-op once the store already holds a page.
  const warmProducts = () => {
    void prefetchProducts()
  }

  return (
    <Sidebar collapsible="offcanvas" side="right" {...props}>
      <SidebarHeader>
        {/* Desktop: full brand lockup with subtitle. Hidden on mobile. */}
        <div className="hidden items-center gap-2.5 px-0 py-1 transition-[gap] duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] group-data-[collapsible=icon]:gap-0 motion-reduce:transition-none md:flex">
          <span
            aria-hidden="true"
            className="flex size-10 shrink-0 items-center justify-center rounded-2xl bg-linear-to-br from-primary via-primary to-primary/65 text-primary-foreground shadow-sm ring-1 ring-foreground/10"
          >
            <span className="size-6.5 bg-current mask-[url('/icons/chaharsooq.svg')] mask-contain mask-center mask-no-repeat" />
          </span>
          <span className="sidebar-collapse-label flex min-w-0 flex-col gap-0.5">
            <span className="text-[15px] leading-5 font-extrabold tracking-tight">
              چهارسوق
            </span>
            <span className="text-[11px] leading-4 text-muted-foreground">
              پنل مدیریت فروشگاه
            </span>
          </span>
        </div>
        {/* Mobile (ChatGPT-app style): flat single-line brand + explicit
            close affordance. The sheet hides its default close button, so
            this X is the only dismiss control besides the scrim. */}
        <div className="flex items-center justify-between px-1 py-1 md:hidden">
          <Link
            href="/dashboard"
            onClick={closeMobileSidebar}
            aria-label="چهارسوق — رفتن به داشبورد"
            className="flex min-w-0 items-center gap-2.5 rounded-full"
          >
            <span
              aria-hidden="true"
              className="flex size-8 shrink-0 items-center justify-center rounded-full bg-foreground text-background"
            >
              <span className="size-5.5 bg-current mask-[url('/icons/chaharsooq.svg')] mask-contain mask-center mask-no-repeat" />
            </span>
            <span className="truncate text-[15px] leading-5 font-semibold tracking-tight">
              چهارسوق
            </span>
          </Link>
          <Button
            variant="ghost"
            size="icon"
            onClick={closeMobileSidebar}
            aria-label="بستن منو"
            className="size-9 shrink-0 rounded-full"
          >
            <X className="size-5" aria-hidden="true" />
            <span className="sr-only">بستن منو</span>
          </Button>
        </div>
      </SidebarHeader>
      <SidebarContent>
        {nav.map((entry) => (
          <SidebarGroup key={entry.group}>
            <SidebarGroupLabel>{entry.group}</SidebarGroupLabel>
            <SidebarMenu>
              {entry.items.map((item) =>
                item.children ? (
                  <SidebarMenuItem key={item.label}>
                    <SidebarMenuButton
                      render={
                        <button
                          type="button"
                          aria-expanded={settingsOpen}
                          onClick={() => setSettingsOpen((open) => !open)}
                        >
                          <item.icon className="sidebar-collapse-icon" />
                          <span className="sidebar-collapse-label">
                            {item.label}
                          </span>
                          <ChevronDown
                            className={`sidebar-collapse-fade ms-auto size-4 transition-[rotate] duration-200 ${
                              settingsOpen ? "rotate-180" : ""
                            } motion-reduce:transition-none`}
                            aria-hidden="true"
                          />
                        </button>
                      }
                      tooltip={item.label}
                      isActive={item.children.some((child) =>
                        isLinkActive(child.href, pathname)
                      )}
                    />
                    <div
                      className="sidebar-submenu-grid"
                      data-open={settingsOpen}
                    >
                      <div>
                        <SidebarMenuSub>
                          {item.children.map((child) => (
                            <SidebarMenuSubItem key={child.href}>
                              <SidebarMenuSubButton
                                render={
                                  <Link
                                    href={child.href}
                                    onClick={closeMobileSidebar}
                                  >
                                    <child.icon
                                      className="sidebar-collapse-icon"
                                      aria-hidden="true"
                                    />
                                    <span>{child.label}</span>
                                  </Link>
                                }
                                isActive={isLinkActive(child.href, pathname)}
                              />
                            </SidebarMenuSubItem>
                          ))}
                        </SidebarMenuSub>
                      </div>
                    </div>
                  </SidebarMenuItem>
                ) : item.href ? (
                  <SidebarMenuItem key={item.href}>
                    <SidebarMenuButton
                      render={
                        <Link
                          href={item.href}
                          prefetch={
                            item.href === "/products" ? true : undefined
                          }
                          onPointerEnter={
                            item.href === "/products" ? warmProducts : undefined
                          }
                          onFocus={
                            item.href === "/products" ? warmProducts : undefined
                          }
                          onClick={closeMobileSidebar}
                        >
                          <item.icon className="sidebar-collapse-icon" />
                          <span className="sidebar-collapse-label">
                            {item.label}
                          </span>
                        </Link>
                      }
                      tooltip={item.label}
                      isActive={isLinkActive(item.href, pathname)}
                    />
                  </SidebarMenuItem>
                ) : (
                  <SidebarMenuItem key={item.label}>
                    <div className="relative">
                      <SidebarMenuButton
                        render={
                          <span
                            aria-disabled="true"
                            tabIndex={-1}
                            aria-label={`${item.label} — به‌زودی`}
                            className="opacity-60"
                          >
                            <item.icon className="sidebar-collapse-icon" />
                            <span className="sidebar-collapse-label">
                              {item.label}
                            </span>
                          </span>
                        }
                        tooltip={`${item.label} — به‌زودی`}
                      />
                      <Badge
                        variant="secondary"
                        className="sidebar-collapse-fade absolute inset-e-2 top-1/2 h-5 -translate-y-1/2 px-1.5 text-[10px]"
                      >
                        به‌زودی
                      </Badge>
                    </div>
                  </SidebarMenuItem>
                )
              )}
            </SidebarMenu>
          </SidebarGroup>
        ))}
      </SidebarContent>
      <SidebarFooter>
        <LogoutMenuItem />
      </SidebarFooter>
    </Sidebar>
  )
}
