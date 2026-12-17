import { SettingsSectionSkeleton } from "../_components/settings-section-skeleton"

export default function SyncSettingsLoading() {
  return (
    <div className="flex flex-col gap-4" aria-label="در حال بارگذاری تنظیمات">
      {Array.from({ length: 3 }, (_, i) => (
        <SettingsSectionSkeleton key={i} fields={2} />
      ))}
    </div>
  )
}
