"use client"

import * as React from "react"

// Estimated row height (px) used before a row is measured. Real heights are
// observed per row (see below); the estimate only sizes the initial spacers.
const EST_ROW_HEIGHT = 52
// Rows rendered above/below the viewport so fast scrolling never flashes gaps.
const OVERSCAN_ROWS = 8
// First paint (and SSR) renders this many rows deterministically.
const INITIAL_ROWS = 40

type RowWindow = {
  start: number
  end: number
  topPad: number
  bottomPad: number
}

interface WindowedRowsOptions {
  /** Fallback height before a row has been measured. */
  estimatedRowHeight?: number
  /** Rows rendered on the first paint, before measurement kicks in. */
  initialRows?: number
}

/** Deterministic first-paint window (also used for SSR). */
export function initialRowWindow(
  count: number,
  options: WindowedRowsOptions = {}
): RowWindow {
  const estimatedRowHeight = options.estimatedRowHeight ?? EST_ROW_HEIGHT
  const initialRows = options.initialRows ?? INITIAL_ROWS
  const end = Math.min(count, initialRows)
  return {
    start: 0,
    end,
    topPad: 0,
    bottomPad: (count - end) * estimatedRowHeight,
  }
}

/**
 * Windowed rendering for long tables ("show all" renders the whole catalog).
 * Only the viewport slice + overscan stays mounted, so a sidebar toggle or a
 * theme flip reflows dozens of rows instead of thousands.
 *
 * Rows keep variable heights: each rendered row is measured with a shared
 * ResizeObserver (keyed by item id, so widths changing mid-animation just
 * refresh the cache) and spacers fill the rest. No new dependency.
 *
 * The scroll container is the dashboard scroll div
 * (`[data-slot="dashboard-scroll"]` in the dashboard layout); the table
 * itself only scrolls horizontally.
 */
export function useWindowedRows<
  C extends HTMLElement = HTMLTableSectionElement,
>(
  count: number,
  keyAt: (index: number) => string | number,
  options: WindowedRowsOptions = {}
): {
  bodyRef: React.RefObject<C | null>
  observeRow: (index: number) => (el: HTMLElement | null) => void
  win: RowWindow
} {
  const estimatedRowHeight = options.estimatedRowHeight ?? EST_ROW_HEIGHT
  const bodyRef = React.useRef<C | null>(null)
  const rowEls = React.useRef(new Map<number, HTMLElement>())
  const heights = React.useRef(new Map<string | number, number>())
  const roRef = React.useRef<ResizeObserver | null>(null)
  const rafRef = React.useRef(0)
  const keyAtRef = React.useRef(keyAt)
  keyAtRef.current = keyAt
  const countRef = React.useRef(count)
  countRef.current = count

  // Prefix sums of row heights (length count + 1). Rebuilt only when a row
  // is measured or the row count changes; scrolling then does binary search
  // instead of walking every row on each animation frame.
  const prefixRef = React.useRef<number[] | null>(null)
  const prefixKeyAtRef = React.useRef<
    ((index: number) => string | number) | null
  >(null)

  const [win, setWin] = React.useState<RowWindow>(() =>
    initialRowWindow(count, options)
  )

  const recompute = React.useCallback(() => {
    rafRef.current = 0
    const body = bodyRef.current
    const container = body?.closest(
      '[data-slot="dashboard-scroll"]'
    ) as HTMLElement | null
    // No scroll container (or SSR): render everything.
    if (!body || !container) {
      setWin((w) =>
        w.start === 0 &&
        w.end === countRef.current &&
        w.topPad === 0 &&
        w.bottomPad === 0
          ? w
          : { start: 0, end: countRef.current, topPad: 0, bottomPad: 0 }
      )
      return
    }
    const count = countRef.current
    const bodyRect = body.getBoundingClientRect()
    const containerRect = container.getBoundingClientRect()
    // Layout offset of the tbody inside the scroll container (constant).
    const tbodyOffset = container.scrollTop + (bodyRect.top - containerRect.top)
    // How far the container scrolled past the tbody top (negative above it).
    const scrolled = container.scrollTop - tbodyOffset
    const viewTop = Math.max(0, scrolled - OVERSCAN_ROWS * estimatedRowHeight)
    const viewBottom =
      scrolled + containerRect.height + OVERSCAN_ROWS * estimatedRowHeight

    if (count === 0) {
      setWin((w) =>
        w.start === 0 && w.end === 0 && w.topPad === 0 && w.bottomPad === 0
          ? w
          : { start: 0, end: 0, topPad: 0, bottomPad: 0 }
      )
      return
    }
    let prefix = prefixRef.current
    if (
      prefix === null ||
      prefix.length !== count + 1 ||
      prefixKeyAtRef.current !== keyAtRef.current
    ) {
      const rebuilt: number[] = [0]
      let running = 0
      for (let i = 0; i < count; i++) {
        const h = heights.current.get(keyAtRef.current(i)) ?? estimatedRowHeight
        running += h
        rebuilt.push(running)
      }
      prefix = rebuilt
      prefixRef.current = rebuilt
      prefixKeyAtRef.current = keyAtRef.current
    }
    const heightAt = (index: number) => prefix?.[index] ?? 0
    // Largest start whose prefix <= viewTop (all rows above fully hidden).
    let lo = 0
    let hi = count + 1
    while (lo < hi) {
      const mid = (lo + hi) >> 1
      if (heightAt(mid) <= viewTop) lo = mid + 1
      else hi = mid
    }
    const start = Math.min(count, Math.max(0, lo - 1))
    // First index whose prefix >= viewBottom (rows with top < viewBottom stay).
    lo = 0
    hi = count + 1
    while (lo < hi) {
      const mid = (lo + hi) >> 1
      if (heightAt(mid) < viewBottom) lo = mid + 1
      else hi = mid
    }
    const end = Math.min(count, Math.max(start, lo))
    const topPad = heightAt(start)
    const bottomPad = Math.max(0, heightAt(count) - heightAt(end))

    setWin((w) =>
      w.start === start &&
      w.end === end &&
      Math.abs(w.topPad - topPad) < 1 &&
      Math.abs(w.bottomPad - bottomPad) < 1
        ? w
        : { start, end, topPad, bottomPad }
    )
  }, [estimatedRowHeight])

  const schedule = React.useCallback(() => {
    if (rafRef.current) return
    rafRef.current = requestAnimationFrame(() => recompute())
  }, [recompute])

  // A new list order (sort/filter/page) has a new keyAt callback even when the
  // row count is unchanged: recompute the prefix sums and visible window.
  React.useEffect(() => {
    schedule()
  }, [keyAt, count, schedule])

  // Attach once rows exist. NOTE: this must depend on `count`, not run as a
  // mount-only effect: on first mount the table shows the skeleton (no
  // tbody), so a mount-only effect would early-return and never attach the
  // scroll listener — leaving the window stuck on the first rows forever.
  React.useEffect(() => {
    if (count === 0) return
    const body = bodyRef.current
    const container = body?.closest(
      '[data-slot="dashboard-scroll"]'
    ) as HTMLElement | null
    if (!body || !container) return

    const ro = new ResizeObserver((entries) => {
      let changed = false
      for (const entry of entries) {
        if (entry.target === container) {
          changed = true
          continue
        }
        const index = Number((entry.target as HTMLElement).dataset.vi)
        if (!Number.isInteger(index)) continue
        const h = entry.contentRect.height
        const prev = heights.current.get(keyAtRef.current(index))
        if (h > 0 && (prev === undefined || Math.abs(prev - h) > 0.5)) {
          heights.current.set(keyAtRef.current(index), h)
          prefixRef.current = null
          changed = true
        }
      }
      if (changed) schedule()
    })
    roRef.current = ro
    rowEls.current.forEach((el) => ro.observe(el))
    ro.observe(container)

    const onScroll = () => schedule()
    container.addEventListener("scroll", onScroll, { passive: true })
    // Catches restored scroll positions (back/forward navigation).
    schedule()
    return () => {
      container.removeEventListener("scroll", onScroll)
      ro.disconnect()
      roRef.current = null
      if (rafRef.current) cancelAnimationFrame(rafRef.current)
      rafRef.current = 0
    }
  }, [count, schedule])

  // Stable per-index callbacks: a fresh closure every render would make
  // React detach/reattach every row ref on each scroll render.
  const cbCache = React.useRef(
    new Map<number, (el: HTMLElement | null) => void>()
  )
  const observeRow = React.useCallback((index: number) => {
    let cb = cbCache.current.get(index)
    if (!cb) {
      cb = (el: HTMLElement | null) => {
        const prev = rowEls.current.get(index)
        if (prev && prev !== el) {
          roRef.current?.unobserve(prev)
          rowEls.current.delete(index)
        }
        if (el) {
          el.dataset.vi = String(index)
          rowEls.current.set(index, el)
          roRef.current?.observe(el)
        }
      }
      cbCache.current.set(index, cb)
    }
    return cb
  }, [])

  // Drop element refs that no longer exist (unmounted rows).
  React.useEffect(() => {
    rowEls.current.forEach((el, index) => {
      if (!el.isConnected) {
        roRef.current?.unobserve(el)
        rowEls.current.delete(index)
      }
    })
  }, [win, count])

  return { bodyRef, observeRow, win }
}
