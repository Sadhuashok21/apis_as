from django.contrib import admin
from .models import (
    Accomdation,
    Stations,
    TrainAccomdation,
    TrainOperatingDays,
    Trains,
    TrainStops,
)


class TrainOperatingDaysInline(admin.TabularInline):
    model = TrainOperatingDays
    extra = 1


class TrainAccomdationInline(admin.TabularInline):
    model = TrainAccomdation
    extra = 1


class TrainStopsInline(admin.TabularInline):
    model = TrainStops
    extra = 1


@admin.register(Stations)
class StationsAdmin(admin.ModelAdmin):
    list_display = ("id", "station_code", "station_name")
    search_fields = ("station_code", "station_name")
    ordering = ("station_name",)


@admin.register(Trains)
class TrainsAdmin(admin.ModelAdmin):
    list_display = (
        "train_no",
        "train_name",
        "from_station",
        "to_station",
        "train_type",
        "total_distance_km",
        "is_active",
    )
    list_filter = ("is_active", "train_type")
    search_fields = (
        "train_no",
        "train_name",
        "from_station__station_name",
        "from_station__station_code",
        "to_station__station_name",
        "to_station__station_code",
    )
    inlines = [TrainOperatingDaysInline, TrainAccomdationInline, TrainStopsInline]


@admin.register(TrainOperatingDays)
class TrainOperatingDaysAdmin(admin.ModelAdmin):
    list_display = ("id", "train", "day")
    list_filter = ("day",)
    search_fields = ("train__train_no", "train__train_name")


@admin.register(Accomdation)
class AccomdationAdmin(admin.ModelAdmin):
    list_display = ("id", "class_code", "class_name", "is_ac", "is_seating")
    list_filter = ("is_ac", "is_seating")
    search_fields = ("class_code", "class_name")


@admin.register(TrainAccomdation)
class TrainAccomdationAdmin(admin.ModelAdmin):
    list_display = ("id", "train", "accommodation")
    list_filter = ("accommodation",)
    search_fields = ("train__train_no", "train__train_name", "accommodation__class_code")


@admin.register(TrainStops)
class TrainStopsAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "train",
        "stop_sequence",
        "station",
        "distance_from_source_km",
        "is_stop",
        "is_destination",
        "arrival_time",
        "departure_time",
        "day_count",
        "via_station_note",
        "to_table_no",
        "table_page_no",
    )
    list_filter = ("is_stop", "is_destination", "day_count")
    search_fields = (
        "train__train_no",
        "train__train_name",
        "station__station_name",
        "station__station_code",
        "via_station_note",
    )
