import { SettingsSectionSkeleton } from "../_components/settings-section-skeleton"

export default function AppearanceSettingsLoading() {
  return (
    <div className="flex flex-col gap-4" aria-label="در حال بارگذاری تنظیمات">
      <SettingsSectionSkeleton fields={1} />
      <SettingsSectionSkeleton fields={1} />
      <SettingsSectionSkeleton fields={2} />
    </div>
  )
}
