import { redirect } from "next/navigation"

/** Pricing moved under settings; keep old bookmarks working. */
export default function LegacyPricingPage() {
  redirect("/settings/pricing")
}
