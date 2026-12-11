from django.contrib import admin

from .models import CleaningPhoto, CleaningRecord, Meter, MeterReading, Site


class MeterInline(admin.TabularInline):
    model = Meter
    extra = 1
    fields = ["name", "multiplying_factor", "unit", "display_order", "is_active"]


@admin.register(Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ["name", "location", "capacity_kw", "panel_count", "display_order", "is_active"]
    list_editable = ["display_order", "is_active"]
    inlines = [MeterInline]


@admin.register(Meter)
class MeterAdmin(admin.ModelAdmin):
    list_display = ["name", "site", "multiplying_factor", "unit", "display_order", "is_active"]
    list_filter = ["site", "is_active"]


class CleaningPhotoInline(admin.TabularInline):
    model = CleaningPhoto
    extra = 0


@admin.register(CleaningRecord)
class CleaningRecordAdmin(admin.ModelAdmin):
    list_display = ["date", "site", "cleaner_name", "panels_cleaned", "uploaded_by"]
    list_filter = ["site", "date"]
    inlines = [CleaningPhotoInline]


@admin.register(MeterReading)
class MeterReadingAdmin(admin.ModelAdmin):
    list_display = ["date", "meter", "reading", "multiplying_factor", "inverter_generation", "status", "entered_by"]
    list_filter = ["meter__site", "meter", "date"]
