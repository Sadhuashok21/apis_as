from __future__ import annotations

import csv
import io
import json
import re
from datetime import time
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from .models import (
    Accomdation,
    Stations,
    TrainAccomdation,
    TrainOperatingDays,
    Trains,
    TrainStops,
)


DAY_ALIAS_MAP = {
    "MON": "MON",
    "MONDAY": "MON",
    "TUE": "TUE",
    "TUES": "TUE",
    "TUESDAY": "TUE",
    "WED": "WED",
    "WEDNESDAY": "WED",
    "THU": "THU",
    "THUR": "THU",
    "THURS": "THU",
    "THURSDAY": "THU",
    "FRI": "FRI",
    "FRIDAY": "FRI",
    "SAT": "SAT",
    "SATURDAY": "SAT",
    "SUN": "SUN",
    "SUNDAY": "SUN",
}

ALL_WEEK_DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]

KNOWN_CLASS_META: Dict[str, Tuple[str, bool, bool]] = {
    "1A": ("First AC", True, False),
    "2A": ("AC 2 Tier", True, False),
    "3A": ("AC 3 Tier", True, False),
    "3E": ("AC 3 Economy", True, False),
    "EC": ("Executive Chair Car", True, True),
    "CC": ("AC Chair Car", True, True),
    "EA": ("Executive Anubhuti", True, True),
    "FC": ("First Class", False, False),
    "SL": ("Sleeper Class", False, False),
    "2S": ("Second Sitting", False, True),
    "II": ("Second Class / General", False, True),
    "GN": ("General Unreserved", False, True),
    "P": ("Pantry / Passenger Class", False, False),
}


def _parse_json_body(request) -> Dict[str, Any]:
    if not request.body:
        return {}
    return json.loads(request.body.decode("utf-8"))


def _parse_time_value(raw: Any) -> Optional[time]:
    if raw is None or raw == "":
        return None
    text = str(raw).strip()
    if not text:
        return None
    for fmt in ("%H:%M:%S", "%H:%M"):
        m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", text)
        if m:
            hh = int(m.group(1))
            mm = int(m.group(2))
            ss = int(m.group(3) or 0)
            if 0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59:
                return time(hh, mm, ss)
    return None


def _parse_decimal(raw: Any) -> Optional[Decimal]:
    if raw is None or raw == "":
        return None
    try:
        return Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _make_station_code(name: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9]+", name.upper())
    if not tokens:
        base = "STN"
    elif len(tokens) == 1:
        base = tokens[0][:6]
    else:
        base = "".join(tok[0] for tok in tokens[:4])
        if len(base) < 3:
            base = (tokens[0][:3] + tokens[-1][:3])[:6]
    base = base[:10]
    candidate = base
    suffix = 1
    while Stations.objects.filter(station_code=candidate).exists():
        suf = str(suffix)
        candidate = f"{base[: 10 - len(suf)]}{suf}"
        suffix += 1
    return candidate


def _get_or_create_station(
    station_name: Optional[str],
    station_code: Optional[str] = None,
) -> Tuple[Stations, bool]:
    code = (station_code or "").strip().upper()[:10]
    name = (station_name or "").strip()[:100]

    if code:
        existing = Stations.objects.filter(station_code__iexact=code).first()
        if existing:
            return existing, False
        created = Stations.objects.create(
            station_code=code,
            station_name=name or code,
        )
        return created, True

    if name:
        existing = Stations.objects.filter(station_name__iexact=name).first()
        if existing:
            return existing, False
        generated_code = _make_station_code(name)
        created = Stations.objects.create(
            station_code=generated_code,
            station_name=name,
        )
        return created, True

    fallback, created = Stations.objects.get_or_create(
        station_code="SRC",
        defaults={"station_name": "Source Station"},
    )
    return fallback, created


def _infer_origin_from_train_name(train_name: str, destination_name: str) -> str:
    cleaned = re.sub(
        r"\b(Express|Superfast|Mail|Passenger|Special|Garib Rath|Amrit Bharat|Vande Bharat|Shatabdi|Rajdhani|Duronto)\b",
        "",
        train_name,
        flags=re.IGNORECASE,
    ).strip()
    if destination_name:
        cleaned = re.sub(re.escape(destination_name), "", cleaned, flags=re.IGNORECASE).strip()
    words = [w for w in cleaned.split() if w]
    if not words:
        return "Source Station"
    if len(words) >= 2 and words[0].lower() in ("new", "anand", "prayag", "sri", "lokmanya"):
        return " ".join(words[:2])[:100]
    return words[0][:100]


def _normalize_days(raw_days: Any) -> List[str]:
    if raw_days is None or raw_days == "":
        return []
    if isinstance(raw_days, str):
        val = raw_days.strip().upper()
        if val in ("DAILY", "ALL", "ALL DAYS"):
            return list(ALL_WEEK_DAYS)
        parts = [p.strip().upper() for p in re.split(r"[,\s/]+", val) if p.strip()]
    elif isinstance(raw_days, list):
        parts = [str(p).strip().upper() for p in raw_days if str(p).strip()]
    else:
        return []

    numeric_day_map = {
        "1": "MON",
        "2": "TUE",
        "3": "WED",
        "4": "THU",
        "5": "FRI",
        "6": "SAT",
        "7": "SUN",
    }
    resolved: List[str] = []
    for p in parts:
        if p in ("DAILY", "ALL", "ALL DAYS"):
            return list(ALL_WEEK_DAYS)
        code = DAY_ALIAS_MAP.get(p) or numeric_day_map.get(p)
        if code and code not in resolved:
            resolved.append(code)
    return resolved


def _get_or_create_accommodation(class_code: str) -> Tuple[Accomdation, bool]:
    code = class_code.strip().upper()[:10]
    existing = Accomdation.objects.filter(class_code__iexact=code).first()
    if existing:
        return existing, False
    class_name, is_ac, is_seating = KNOWN_CLASS_META.get(
        code, (f"Class {code}", False, False)
    )
    obj = Accomdation.objects.create(
        class_code=code,
        class_name=class_name,
        is_ac=is_ac,
        is_seating=is_seating,
    )
    return obj, True


def _serialize_train(train: Trains) -> Dict[str, Any]:
    days = [od.day for od in train.operating_days.all()]
    classes = [ta.accommodation.class_code for ta in train.accommodations.all()]
    stops_count = getattr(train, "stops_count_val", None)
    if stops_count is None:
        stops_count = train.stops.count()
    return {
        "id": train.id,
        "train_no": train.train_no,
        "train_name": train.train_name,
        "from_station_code": train.from_station.station_code,
        "from_station_name": train.from_station.station_name,
        "to_station_code": train.to_station.station_code,
        "to_station_name": train.to_station.station_name,
        "train_type": train.train_type or "",
        "total_distance_km": str(train.total_distance_km) if train.total_distance_km is not None else "",
        "is_active": train.is_active,
        "operating_days": days,
        "classes": classes,
        "stops_count": stops_count,
    }


@csrf_exempt
def admin_transport_hub(request):
    """Return all Transport Hub tables (trains, stations, accommodations, stops) for the Admin Panel."""
    if request.method != "GET":
        return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)
    try:
        trains_qs = (
            Trains.objects.select_related("from_station", "to_station")
            .prefetch_related("operating_days", "accommodations__accommodation")
            .annotate(stops_count_val=Count("stops", distinct=True))
            .order_by("train_no")
        )
        stations_qs = Stations.objects.all().order_by("station_name")
        accom_qs = Accomdation.objects.all().order_by("class_code")
        stops_qs = TrainStops.objects.select_related("train", "station").order_by("train__train_no", "stop_sequence", "id")

        trains_list = [_serialize_train(t) for t in trains_qs]
        stations_list = [
            {
                "id": s.id,
                "station_code": s.station_code,
                "station_name": s.station_name,
            }
            for s in stations_qs
        ]
        accommodations_list = [
            {
                "id": a.id,
                "class_code": a.class_code,
                "class_name": a.class_name,
                "is_ac": a.is_ac,
                "is_seating": a.is_seating,
                "description": a.description or "",
            }
            for a in accom_qs
        ]
        stops_list = [
            {
                "id": st.id,
                "train_id": st.train_id,
                "train_no": st.train.train_no,
                "train_name": st.train.train_name,
                "station_id": st.station_id,
                "station_code": st.station.station_code,
                "station_name": st.station.station_name,
                "stop_sequence": st.stop_sequence,
                "is_stop": st.is_stop,
                "is_destination": st.is_destination,
                "arrival_time": st.arrival_time.strftime("%H:%M") if st.arrival_time else "",
                "departure_time": st.departure_time.strftime("%H:%M") if st.departure_time else "",
                "distance_from_source_km": str(st.distance_from_source_km) if st.distance_from_source_km is not None else "",
                "day_count": st.day_count,
                "via_station_note": st.via_station_note or "",
                "to_table_no": st.to_table_no or "",
                "table_page_no": st.table_page_no or "",
            }
            for st in stops_qs
        ]
        operating_days_list = [
            {
                "id": od.id,
                "train_id": od.train_id,
                "train_no": od.train.train_no,
                "train_name": od.train.train_name,
                "day": od.day,
            }
            for od in TrainOperatingDays.objects.select_related("train").order_by("train__train_no", "day")
        ]
        train_accom_list = [
            {
                "id": ta.id,
                "train_id": ta.train_id,
                "train_no": ta.train.train_no,
                "train_name": ta.train.train_name,
                "accommodation_id": ta.accommodation_id,
                "class_code": ta.accommodation.class_code,
                "class_name": ta.accommodation.class_name,
            }
            for ta in TrainAccomdation.objects.select_related("train", "accommodation").order_by("train__train_no", "accommodation__class_code")
        ]

        return JsonResponse({
            "status": True,
            "stats": {
                "trains_count": len(trains_list),
                "stations_count": len(stations_list),
                "accommodations_count": len(accommodations_list),
                "stops_count": len(stops_list),
                "operating_days_count": len(operating_days_list),
                "train_accommodations_count": len(train_accom_list),
            },
            "trains": trains_list,
            "stations": stations_list,
            "accommodations": accommodations_list,
            "stops": stops_list,
            "operating_days": operating_days_list,
            "train_accommodations": train_accom_list,
        })
    except Exception as exc:
        return JsonResponse({"status": False, "error": str(exc)}, status=500)


def _extract_station_entry(item: Any) -> Optional[Tuple[str, str]]:
    if not isinstance(item, dict):
        return None
    src = item.get("properties") if isinstance(item.get("properties"), dict) else item
    if not isinstance(src, dict):
        return None
    raw_code = (
        src.get("station_code")
        or src.get("code")
        or src.get("stnCode")
        or src.get("stn_code")
        or src.get("STATION_CODE")
    )
    raw_name = (
        src.get("station_name")
        or src.get("name")
        or src.get("stnName")
        or src.get("stn_name")
        or src.get("STATION_NAME")
    )
    code = str(raw_code or "").strip().upper()[:10]
    name = str(raw_name or "").strip()[:100]
    if not code and not name:
        return None
    return code, name


def _bulk_import_stations(station_items: List[Any], summary: Dict[str, Any]) -> None:
    existing_codes = {
        c.upper() for c in Stations.objects.values_list("station_code", flat=True)
    }
    to_create: List[Stations] = []
    seen_codes = set(existing_codes)

    for idx, item in enumerate(station_items):
        parsed = _extract_station_entry(item)
        if not parsed:
            summary["skipped"] += 1
            continue
        code, name = parsed
        if not code:
            if not name:
                summary["skipped"] += 1
                continue
            code = _make_station_code(name)
            while code in seen_codes:
                code = _make_station_code(f"{name}{len(seen_codes)}")
        if code in seen_codes:
            summary["skipped"] += 1
            continue
        seen_codes.add(code)
        to_create.append(Stations(station_code=code, station_name=name or code))

    if to_create:
        Stations.objects.bulk_create(to_create, batch_size=500, ignore_conflicts=True)
        summary["stations_created"] += len(to_create)


@csrf_exempt
def admin_transport_import_json(request):
    """Import trains JSON (train_routes.json) and/or stations JSON (stations.json) into Transport Hub tables."""
    if request.method != "POST":
        return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)

    try:
        if request.FILES.get("file"):
            raw_text = request.FILES["file"].read().decode("utf-8-sig", errors="replace")
            payload = json.loads(raw_text)
        else:
            payload = _parse_json_body(request)
    except Exception as exc:
        return JsonResponse({"status": False, "error": f"Invalid JSON file: {exc}"}, status=400)

    page_no = ""
    trains_data: List[Any] = []
    stations_data: List[Any] = []

    if isinstance(payload, list):
        first_dict = next((x for x in payload if isinstance(x, dict)), None)
        if first_dict and (first_dict.get("train_no") is not None or first_dict.get("train_number") is not None):
            trains_data = payload
        elif first_dict and _extract_station_entry(first_dict) is not None:
            stations_data = payload
        else:
            trains_data = payload
    elif isinstance(payload, dict):
        if payload.get("page") is not None:
            page_no = str(payload.get("page"))[:20]
        if isinstance(payload.get("stations"), list):
            stations_data = payload["stations"]
        elif isinstance(payload.get("features"), list):
            stations_data = payload["features"]
        if isinstance(payload.get("trains"), list):
            trains_data = payload["trains"]
        elif isinstance(payload.get("train_name_index"), list):
            trains_data = payload["train_name_index"]
        if not stations_data and not trains_data and isinstance(payload.get("data"), list):
            first_dict = next((x for x in payload["data"] if isinstance(x, dict)), None)
            if first_dict and _extract_station_entry(first_dict) is not None:
                stations_data = payload["data"]
            else:
                trains_data = payload["data"]
        if not stations_data and not trains_data:
            return JsonResponse(
                {"status": False, "error": "JSON must be an array or an object with 'trains', 'train_name_index', 'stations', or 'features'."},
                status=400,
            )
    else:
        return JsonResponse(
            {"status": False, "error": "JSON must be an array or an object with 'trains' or 'stations'."},
            status=400,
        )

    summary = {
        "trains_created": 0,
        "trains_updated": 0,
        "stations_created": 0,
        "accommodations_created": 0,
        "operating_days_created": 0,
        "stops_created": 0,
        "skipped": 0,
        "errors": [],
    }

    try:
        with transaction.atomic():
            if stations_data:
                _bulk_import_stations(stations_data, summary)

            for idx, item in enumerate(trains_data):
                if not isinstance(item, dict):
                    summary["skipped"] += 1
                    continue

                raw_no = item.get("train_no") if item.get("train_no") is not None else item.get("train_number")
                train_name = str(item.get("train_name") or "").strip()[:100]
                raw_no_parts = [p.strip() for p in re.split(r"[/,]+", str(raw_no if raw_no is not None else "")) if p.strip()]
                train_nos: List[int] = []
                try:
                    for part in raw_no_parts:
                        train_nos.append(int(part))
                except (TypeError, ValueError):
                    train_nos = []
                if not train_nos:
                    summary["skipped"] += 1
                    summary["errors"].append(f"Row {idx + 1}: invalid train_number '{raw_no}'")
                    continue

                if not train_name:
                    summary["skipped"] += 1
                    summary["errors"].append(f"Train #{train_nos[0]}: missing train_name")
                    continue

                to_name = str(item.get("destination_station") or item.get("destination") or item.get("to_station") or item.get("to_station_name") or "").strip()
                to_code = str(item.get("to_station_code") or item.get("destination_code") or "").strip()
                to_station, to_created = _get_or_create_station(to_name or "Destination", to_code)
                if to_created:
                    summary["stations_created"] += 1

                from_name = str(item.get("source_station") or item.get("origin") or item.get("from_station") or item.get("from_station_name") or "").strip()
                from_code = str(item.get("from_station_code") or item.get("origin_code") or "").strip()
                if not from_name and not from_code:
                    from_name = _infer_origin_from_train_name(train_name, to_station.station_name)
                from_station, from_created = _get_or_create_station(from_name, from_code)
                if from_created:
                    summary["stations_created"] += 1

                train_type = str(item.get("train_type") or item.get("own") or "").strip()[:50] or None
                total_distance = _parse_decimal(item.get("total_distance_km"))
                is_active = bool(item.get("is_active", True))

                raw_days = item.get("schedules") or item.get("departure_days") or item.get("operating_days")
                day_codes = _normalize_days(raw_days)
                if not day_codes:
                    day_codes = _normalize_days(item.get("frequency"))

                primary_train_obj = None
                for pair_idx, train_no in enumerate(train_nos):
                    if Trains.objects.filter(train_no=train_no).exists():
                        summary["skipped"] += 1
                        continue

                    pair_from = from_station if pair_idx % 2 == 0 else to_station
                    pair_to = to_station if pair_idx % 2 == 0 else from_station

                    train_obj = Trains.objects.create(
                        train_no=train_no,
                        train_name=train_name,
                        from_station=pair_from,
                        to_station=pair_to,
                        train_type=train_type,
                        total_distance_km=total_distance,
                        is_active=is_active,
                    )
                    if pair_idx == 0:
                        primary_train_obj = train_obj
                    summary["trains_created"] += 1

                    for day_code in day_codes:
                        _, day_created = TrainOperatingDays.objects.get_or_create(train=train_obj, day=day_code)
                        if day_created:
                            summary["operating_days_created"] += 1

                    for raw_cls in (item.get("classes") or []):
                        code = str(raw_cls or "").strip()
                        if not code:
                            continue
                        acc_obj, acc_created = _get_or_create_accommodation(code)
                        if acc_created:
                            summary["accommodations_created"] += 1
                        TrainAccomdation.objects.get_or_create(train=train_obj, accommodation=acc_obj)

                train_obj = primary_train_obj
                if train_obj is None:
                    continue

                stops_list = item.get("stops")
                if isinstance(stops_list, list) and stops_list:
                    for seq_idx, stop in enumerate(stops_list, start=1):
                        if not isinstance(stop, dict):
                            continue
                        stn_obj, stn_created = _get_or_create_station(
                            stop.get("station_name") or stop.get("station") or to_station.station_name,
                            stop.get("station_code"),
                        )
                        if stn_created:
                            summary["stations_created"] += 1
                        seq = int(stop.get("stop_sequence") or seq_idx)
                        _, stop_created = TrainStops.objects.update_or_create(
                            train=train_obj,
                            station=stn_obj,
                            stop_sequence=seq,
                            defaults={
                                "is_stop": bool(stop.get("is_stop", True)),
                                "is_destination": bool(stop.get("is_destination", False)),
                                "arrival_time": _parse_time_value(stop.get("arrival_time")),
                                "departure_time": _parse_time_value(stop.get("departure_time")),
                                "distance_from_source_km": _parse_decimal(stop.get("distance_from_source_km") or stop.get("km")),
                                "day_count": int(stop.get("day_count") or 1),
                                "via_station_note": str(stop.get("via_station_note") or "").strip()[:100] or None,
                                "to_table_no": str(stop.get("to_table_no") or "").strip()[:20] or None,
                                "table_page_no": str(stop.get("table_page_no") or page_no or "").strip()[:20] or None,
                            },
                        )
                        if stop_created:
                            summary["stops_created"] += 1
                else:
                    arr_t = _parse_time_value(item.get("destination_arrival") or item.get("arrival_time"))
                    dep_t = _parse_time_value(item.get("departure_time"))
                    try:
                        dest_day_count = max(1, int(item.get("day_count") or item.get("day") or 1))
                    except (TypeError, ValueError):
                        dest_day_count = 1
                    next_seq = 1
                    if dep_t is not None:
                        _, stop_created = TrainStops.objects.update_or_create(
                            train=train_obj,
                            station=from_station,
                            stop_sequence=next_seq,
                            defaults={
                                "is_stop": True,
                                "is_destination": False,
                                "arrival_time": None,
                                "departure_time": dep_t,
                                "distance_from_source_km": 0,
                                "day_count": 1,
                                "to_table_no": str(item.get("to_table_no") or "").strip()[:20] or None,
                                "table_page_no": page_no or None,
                            },
                        )
                        if stop_created:
                            summary["stops_created"] += 1
                        next_seq += 1
                    if arr_t is not None:
                        _, stop_created = TrainStops.objects.update_or_create(
                            train=train_obj,
                            station=to_station,
                            stop_sequence=next_seq,
                            defaults={
                                "is_stop": True,
                                "is_destination": True,
                                "arrival_time": arr_t,
                                "departure_time": None,
                                "distance_from_source_km": total_distance,
                                "day_count": dest_day_count,
                                "to_table_no": str(item.get("to_table_no") or "").strip()[:20] or None,
                                "table_page_no": page_no or None,
                            },
                        )
                        if stop_created:
                            summary["stops_created"] += 1

        return JsonResponse({"status": True, "summary": summary})
    except Exception as exc:
        return JsonResponse({"status": False, "error": str(exc)}, status=500)


@csrf_exempt
def admin_transport_stations(request, station_id: Optional[int] = None):
    if request.method == "POST":
        try:
            body = _parse_json_body(request)
            name = str(body.get("station_name") or "").strip()[:100]
            code = str(body.get("station_code") or "").strip().upper()[:10]
            if not name or not code:
                return JsonResponse({"status": False, "error": "station_name and station_code are required."}, status=400)
            if Stations.objects.filter(station_code=code).exists():
                return JsonResponse({"status": False, "error": f"Station code '{code}' already exists."}, status=400)
            st = Stations.objects.create(station_name=name, station_code=code)
            return JsonResponse({"status": True, "station": {"id": st.id, "station_code": st.station_code, "station_name": st.station_name}}, status=201)
        except Exception as exc:
            return JsonResponse({"status": False, "error": str(exc)}, status=500)

    if request.method == "DELETE" and station_id is not None:
        st = Stations.objects.filter(id=station_id).first()
        if not st:
            return JsonResponse({"status": False, "error": "Station not found."}, status=404)
        try:
            st.delete()
            return JsonResponse({"status": True})
        except Exception as exc:
            return JsonResponse({"status": False, "error": f"Cannot delete station referenced by trains/stops: {exc}"}, status=400)

    return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)


@csrf_exempt
def admin_transport_trains(request, train_id: Optional[int] = None):
    if request.method == "POST":
        try:
            body = _parse_json_body(request)
            train_no = int(body.get("train_no"))
            train_name = str(body.get("train_name") or "").strip()[:100]
            from_code = str(body.get("from_station_code") or "").strip().upper()
            to_code = str(body.get("to_station_code") or "").strip().upper()
            if not train_name or not from_code or not to_code:
                return JsonResponse({"status": False, "error": "train_no, train_name, from_station_code, and to_station_code are required."}, status=400)

            from_st = Stations.objects.filter(station_code=from_code).first()
            to_st = Stations.objects.filter(station_code=to_code).first()
            if not from_st or not to_st:
                return JsonResponse({"status": False, "error": "Valid from_station_code and to_station_code are required."}, status=400)

            with transaction.atomic():
                train = Trains.objects.create(
                    train_no=train_no,
                    train_name=train_name,
                    from_station=from_st,
                    to_station=to_st,
                    train_type=str(body.get("train_type") or "").strip()[:50] or None,
                    total_distance_km=_parse_decimal(body.get("total_distance_km")),
                    is_active=bool(body.get("is_active", True)),
                )
                for day_code in _normalize_days(body.get("operating_days")):
                    TrainOperatingDays.objects.get_or_create(train=train, day=day_code)
                for cls_code in (body.get("classes") or []):
                    acc, _ = _get_or_create_accommodation(str(cls_code))
                    TrainAccomdation.objects.get_or_create(train=train, accommodation=acc)
            return JsonResponse({"status": True, "train": _serialize_train(train)}, status=201)
        except Exception as exc:
            return JsonResponse({"status": False, "error": str(exc)}, status=400)

    if request.method in ("PATCH", "PUT") and train_id is not None:
        train = Trains.objects.filter(id=train_id).first()
        if not train:
            return JsonResponse({"status": False, "error": "Train not found."}, status=404)
        try:
            body = _parse_json_body(request)
            with transaction.atomic():
                if "train_no" in body:
                    train.train_no = int(body["train_no"])
                if "train_name" in body:
                    train.train_name = str(body["train_name"]).strip()[:100]
                if "from_station_code" in body:
                    from_st = Stations.objects.filter(station_code=str(body["from_station_code"]).strip().upper()).first()
                    if from_st:
                        train.from_station = from_st
                if "to_station_code" in body:
                    to_st = Stations.objects.filter(station_code=str(body["to_station_code"]).strip().upper()).first()
                    if to_st:
                        train.to_station = to_st
                if "train_type" in body:
                    train.train_type = str(body["train_type"] or "").strip()[:50] or None
                if "total_distance_km" in body:
                    train.total_distance_km = _parse_decimal(body["total_distance_km"])
                if "is_active" in body:
                    train.is_active = bool(body["is_active"])
                train.save()

                if "operating_days" in body:
                    train.operating_days.all().delete()
                    for day_code in _normalize_days(body["operating_days"]):
                        TrainOperatingDays.objects.get_or_create(train=train, day=day_code)
                if "classes" in body:
                    train.accommodations.all().delete()
                    for cls_code in (body["classes"] or []):
                        acc, _ = _get_or_create_accommodation(str(cls_code))
                        TrainAccomdation.objects.get_or_create(train=train, accommodation=acc)
            return JsonResponse({"status": True, "train": _serialize_train(train)})
        except Exception as exc:
            return JsonResponse({"status": False, "error": str(exc)}, status=400)

    if request.method == "DELETE" and train_id is not None:
        train = Trains.objects.filter(id=train_id).first()
        if not train:
            return JsonResponse({"status": False, "error": "Train not found."}, status=404)
        train.delete()
        return JsonResponse({"status": True})

    return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)


@csrf_exempt
def admin_transport_accommodations(request, accom_id: Optional[int] = None):
    if request.method == "POST":
        try:
            body = _parse_json_body(request)
            code = str(body.get("class_code") or "").strip().upper()[:10]
            name = str(body.get("class_name") or "").strip()[:100]
            if not code or not name:
                return JsonResponse({"status": False, "error": "class_code and class_name are required."}, status=400)
            if Accomdation.objects.filter(class_code=code).exists():
                return JsonResponse({"status": False, "error": f"Class code '{code}' already exists."}, status=400)
            acc = Accomdation.objects.create(
                class_code=code,
                class_name=name,
                is_ac=bool(body.get("is_ac", False)),
                is_seating=bool(body.get("is_seating", False)),
                description=str(body.get("description") or "").strip() or None,
            )
            return JsonResponse({"status": True, "accommodation": {"id": acc.id, "class_code": acc.class_code, "class_name": acc.class_name, "is_ac": acc.is_ac, "is_seating": acc.is_seating, "description": acc.description or ""}}, status=201)
        except Exception as exc:
            return JsonResponse({"status": False, "error": str(exc)}, status=400)

    if request.method == "DELETE" and accom_id is not None:
        acc = Accomdation.objects.filter(id=accom_id).first()
        if not acc:
            return JsonResponse({"status": False, "error": "Accommodation not found."}, status=404)
        try:
            acc.delete()
            return JsonResponse({"status": True})
        except Exception as exc:
            return JsonResponse({"status": False, "error": f"Cannot delete accommodation in use: {exc}"}, status=400)

    return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)


@csrf_exempt
def admin_transport_stops(request, stop_id: Optional[int] = None):
    if request.method == "POST":
        try:
            body = _parse_json_body(request)
            train = Trains.objects.filter(id=body.get("train_id")).first()
            station = Stations.objects.filter(id=body.get("station_id")).first()
            if not train or not station:
                return JsonResponse({"status": False, "error": "Valid train_id and station_id are required."}, status=400)
            stop = TrainStops.objects.create(
                train=train,
                station=station,
                stop_sequence=max(1, int(body.get("stop_sequence") or 1)),
                is_stop=bool(body.get("is_stop", True)),
                is_destination=bool(body.get("is_destination", False)),
                arrival_time=_parse_time_value(body.get("arrival_time")),
                departure_time=_parse_time_value(body.get("departure_time")),
                distance_from_source_km=_parse_decimal(body.get("distance_from_source_km")),
                day_count=max(1, int(body.get("day_count") or 1)),
                via_station_note=str(body.get("via_station_note") or "").strip()[:100] or None,
                to_table_no=str(body.get("to_table_no") or "").strip()[:20] or None,
                table_page_no=str(body.get("table_page_no") or "").strip()[:20] or None,
            )
            return JsonResponse({"status": True, "stop": {"id": stop.id}}, status=201)
        except Exception as exc:
            return JsonResponse({"status": False, "error": str(exc)}, status=400)

    if request.method == "DELETE" and stop_id is not None:
        stop = TrainStops.objects.filter(id=stop_id).first()
        if not stop:
            return JsonResponse({"status": False, "error": "Train stop not found."}, status=404)
        stop.delete()
        return JsonResponse({"status": True})

    return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)


@csrf_exempt
def admin_transport_operating_days(request, day_id: Optional[int] = None):
    if request.method == "POST":
        try:
            body = _parse_json_body(request)
            train = Trains.objects.filter(id=body.get("train_id")).first()
            day_codes = _normalize_days(body.get("day"))
            if not train or not day_codes:
                return JsonResponse({"status": False, "error": "Valid train_id and day (MON-SUN) are required."}, status=400)
            od, created = TrainOperatingDays.objects.get_or_create(train=train, day=day_codes[0])
            if not created:
                return JsonResponse({"status": False, "error": f"Train #{train.train_no} already has {day_codes[0]}."}, status=400)
            return JsonResponse({"status": True, "operating_day": {"id": od.id, "train_id": od.train_id, "day": od.day}}, status=201)
        except Exception as exc:
            return JsonResponse({"status": False, "error": str(exc)}, status=400)

    if request.method == "DELETE" and day_id is not None:
        od = TrainOperatingDays.objects.filter(id=day_id).first()
        if not od:
            return JsonResponse({"status": False, "error": "Operating day entry not found."}, status=404)
        od.delete()
        return JsonResponse({"status": True})

    return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)


@csrf_exempt
def admin_transport_train_accommodations(request, ta_id: Optional[int] = None):
    if request.method == "POST":
        try:
            body = _parse_json_body(request)
            train = Trains.objects.filter(id=body.get("train_id")).first()
            acc = Accomdation.objects.filter(id=body.get("accommodation_id")).first()
            if not train or not acc:
                return JsonResponse({"status": False, "error": "Valid train_id and accommodation_id are required."}, status=400)
            ta, created = TrainAccomdation.objects.get_or_create(train=train, accommodation=acc)
            if not created:
                return JsonResponse({"status": False, "error": f"Train #{train.train_no} already has class {acc.class_code}."}, status=400)
            return JsonResponse({"status": True, "train_accommodation": {"id": ta.id, "train_id": ta.train_id, "accommodation_id": ta.accommodation_id}}, status=201)
        except Exception as exc:
            return JsonResponse({"status": False, "error": str(exc)}, status=400)

    if request.method == "DELETE" and ta_id is not None:
        ta = TrainAccomdation.objects.filter(id=ta_id).first()
        if not ta:
            return JsonResponse({"status": False, "error": "Train accommodation link not found."}, status=404)
        ta.delete()
        return JsonResponse({"status": True})

    return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)


def admin_transport_export(request):
    """Export Transport Hub table(s) as downloadable JSON or CSV."""
    if request.method != "GET":
        return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)

    export_format = (request.GET.get("export_format") or "json").strip().lower()
    table = (request.GET.get("table") or "all").strip().lower()

    trains_rows = [_serialize_train(t) for t in Trains.objects.select_related("from_station", "to_station").prefetch_related("operating_days", "accommodations__accommodation", "stops").order_by("train_no")]
    stations_rows = [
        {"id": s.id, "station_code": s.station_code, "station_name": s.station_name}
        for s in Stations.objects.all().order_by("station_name")
    ]
    operating_days_rows = [
        {"id": od.id, "train_id": od.train_id, "train_no": od.train.train_no, "train_name": od.train.train_name, "day": od.day}
        for od in TrainOperatingDays.objects.select_related("train").order_by("train__train_no", "day")
    ]
    accommodations_rows = [
        {"id": a.id, "class_code": a.class_code, "class_name": a.class_name, "is_ac": a.is_ac, "is_seating": a.is_seating, "description": a.description or ""}
        for a in Accomdation.objects.all().order_by("class_code")
    ]
    train_accommodations_rows = [
        {"id": ta.id, "train_id": ta.train_id, "train_no": ta.train.train_no, "train_name": ta.train.train_name, "accommodation_id": ta.accommodation_id, "class_code": ta.accommodation.class_code, "class_name": ta.accommodation.class_name}
        for ta in TrainAccomdation.objects.select_related("train", "accommodation").order_by("train__train_no", "accommodation__class_code")
    ]
    stops_rows = [
        {
            "id": st.id,
            "train_id": st.train_id,
            "train_no": st.train.train_no,
            "train_name": st.train.train_name,
            "stop_sequence": st.stop_sequence,
            "station_code": st.station.station_code,
            "station_name": st.station.station_name,
            "distance_from_source_km": str(st.distance_from_source_km) if st.distance_from_source_km is not None else "",
            "is_stop": st.is_stop,
            "is_destination": st.is_destination,
            "arrival_time": st.arrival_time.strftime("%H:%M") if st.arrival_time else "",
            "departure_time": st.departure_time.strftime("%H:%M") if st.departure_time else "",
            "day_count": st.day_count,
            "via_station_note": st.via_station_note or "",
            "to_table_no": st.to_table_no or "",
            "table_page_no": st.table_page_no or "",
        }
        for st in TrainStops.objects.select_related("train", "station").order_by("train__train_no", "stop_sequence", "id")
    ]

    datasets: Dict[str, List[Dict[str, Any]]] = {
        "trains": trains_rows,
        "stations": stations_rows,
        "operating_days": operating_days_rows,
        "accommodations": accommodations_rows,
        "train_accommodations": train_accommodations_rows,
        "stops": stops_rows,
    }

    if export_format == "csv":
        target_key = table if table in datasets else "trains"
        rows = datasets[target_key]
        buf = io.StringIO()
        if rows:
            fieldnames = list(rows[0].keys())
            writer = csv.DictWriter(buf, fieldnames=fieldnames)
            writer.writeheader()
            for r in rows:
                flat = {
                    k: (", ".join(map(str, v)) if isinstance(v, list) else v)
                    for k, v in r.items()
                }
                writer.writerow(flat)
        else:
            buf.write("No records\n")
        resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="transporthub-{target_key}.csv"'
        return resp

    payload = datasets if table == "all" or table not in datasets else {table: datasets[table]}
    resp = HttpResponse(json.dumps(payload, indent=2), content_type="application/json; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="transporthub-{table}.json"'
    return resp

