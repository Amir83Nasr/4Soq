import { SettingsSectionSkeleton } from "../_components/settings-section-skeleton"

export default function AISettingsLoading() {
  return (
    <div aria-label="در حال بارگذاری تنظیمات">
      <SettingsSectionSkeleton tall />
    </div>
  )
}
