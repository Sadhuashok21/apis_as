import json
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from transporthub.models import (
    Accomdation,
    Stations,
    TrainAccomdation,
    TrainOperatingDays,
    Trains,
    TrainStops,
)


class TransportHubAdminTests(TestCase):
    def test_import_train_routes_json_populates_all_tables(self):
        sample_payload = {
            "page": 71,
            "trains": [
                {
                    "train_number": "15484",
                    "train_name": "Delhi Alipurduar Jn. Sikkim Mahananda Express",
                    "classes": ["2A", "3A", "SL", "II", "P"],
                    "departure_days": "Daily",
                    "destination": "Howrah",
                    "destination_arrival": "08:05",
                },
                {
                    "train_number": "12324",
                    "train_name": "Barmer Howrah Express",
                    "classes": ["2A", "3A", "SL", "II"],
                    "departure_days": ["Wednesday", "Saturday"],
                    "destination": "Howrah",
                    "destination_arrival": None,
                },
            ],
        }
        upload = SimpleUploadedFile(
            "train_routes.json",
            json.dumps(sample_payload).encode("utf-8"),
            content_type="application/json",
        )
        res = self.client.post(
            "/api/admin/transport_hub/import-json/",
            {"file": upload},
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["status"])
        self.assertEqual(data["summary"]["trains_created"], 2)
        self.assertEqual(Trains.objects.count(), 2)
        self.assertGreaterEqual(Stations.objects.count(), 3)
        self.assertEqual(Accomdation.objects.count(), 5)
        self.assertEqual(
            TrainOperatingDays.objects.filter(train__train_no=15484).count(), 7
        )
        self.assertEqual(
            set(
                TrainOperatingDays.objects.filter(train__train_no=12324).values_list(
                    "day", flat=True
                )
            ),
            {"WED", "SAT"},
        )
        self.assertEqual(TrainAccomdation.objects.filter(train__train_no=15484).count(), 5)
        self.assertEqual(TrainStops.objects.filter(train__train_no=15484).count(), 1)

    def test_manual_crud_endpoints_and_listing(self):
        s1 = self.client.post(
            "/api/admin/transport_hub/stations/",
            data=json.dumps({"station_code": "VSKP", "station_name": "Visakhapatnam"}),
            content_type="application/json",
        )
        s2 = self.client.post(
            "/api/admin/transport_hub/stations/",
            data=json.dumps({"station_code": "SC", "station_name": "Secunderabad"}),
            content_type="application/json",
        )
        self.assertEqual(s1.status_code, 201)
        self.assertEqual(s2.status_code, 201)

        acc = self.client.post(
            "/api/admin/transport_hub/accommodations/",
            data=json.dumps(
                {
                    "class_code": "CC",
                    "class_name": "AC Chair Car",
                    "is_ac": True,
                    "is_seating": True,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(acc.status_code, 201)

        tr = self.client.post(
            "/api/admin/transport_hub/trains/",
            data=json.dumps(
                {
                    "train_no": 20833,
                    "train_name": "Vande Bharat Express",
                    "from_station_code": "VSKP",
                    "to_station_code": "SC",
                    "train_type": "Vande Bharat",
                    "total_distance_km": "698.50",
                    "operating_days": ["MON", "TUE", "WED"],
                    "classes": ["CC"],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(tr.status_code, 201)
        train_id = tr.json()["train"]["id"]

        stop = self.client.post(
            "/api/admin/transport_hub/stops/",
            data=json.dumps(
                {
                    "train_id": train_id,
                    "station_id": s2.json()["station"]["id"],
                    "stop_sequence": 2,
                    "is_stop": True,
                    "is_destination": True,
                    "departure_time": "05:45",
                    "arrival_time": "14:15",
                    "distance_from_source_km": "698.50",
                    "day_count": 1,
                    "via_station_note": "GOY",
                    "to_table_no": "18",
                    "table_page_no": "71",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(stop.status_code, 201)

        hub = self.client.get("/api/admin/transport_hub/")
        self.assertEqual(hub.status_code, 200)
        body = hub.json()
        self.assertEqual(body["stats"]["trains_count"], 1)
        self.assertEqual(body["stats"]["stations_count"], 2)
        self.assertEqual(body["stats"]["accommodations_count"], 1)
        self.assertEqual(body["stats"]["stops_count"], 1)
        self.assertEqual(len(body["operating_days"]), 3)
        self.assertEqual(len(body["train_accommodations"]), 1)

        # Operating day & train accommodation endpoints
        od_res = self.client.post(
            "/api/admin/transport_hub/operating-days/",
            data=json.dumps({"train_id": train_id, "day": "FRI"}),
            content_type="application/json",
        )
        self.assertEqual(od_res.status_code, 201)

        # Export JSON & CSV endpoints
        json_exp = self.client.get("/api/admin/transport_hub/export/?export_format=json&table=all")
        self.assertEqual(json_exp.status_code, 200)
        exp_data = json.loads(json_exp.content.decode("utf-8"))
        self.assertIn("trains", exp_data)
        self.assertIn("stations", exp_data)
        self.assertIn("operating_days", exp_data)
        self.assertIn("accommodations", exp_data)
        self.assertIn("train_accommodations", exp_data)
        self.assertIn("stops", exp_data)

        csv_exp = self.client.get("/api/admin/transport_hub/export/?export_format=csv&table=trains")
        self.assertEqual(csv_exp.status_code, 200)
        self.assertIn("20833", csv_exp.content.decode("utf-8"))

    def test_import_stations_json_bulk_formats(self):
        stations_payload = [
            {"code": "NDLS", "name": "New Delhi"},
            {"station_code": "HWH", "station_name": "Howrah Junction"},
            {"stnCode": "BZA", "stnName": "Vijayawada Jn"},
        ]
        upload = SimpleUploadedFile(
            "stations.json",
            json.dumps(stations_payload).encode("utf-8"),
            content_type="application/json",
        )
        res = self.client.post("/api/admin/transport_hub/import-json/", {"file": upload})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["status"])
        self.assertEqual(data["summary"]["stations_created"], 3)
        self.assertEqual(data["summary"]["skipped"], 0)
        self.assertEqual(Stations.objects.count(), 3)

    def test_import_trains_array_with_schedules_frequency_and_source_dest(self):
        trains_payload = [
            {
                "day": 2,
                "own": "CR",
                "train_id": "2TN59MRQVY3FXK2SWI2O",
                "frequency": "Daily",
                "schedules": ["ALL"],
                "train_name": "KUSHINAGAR SPL",
                "arrival_time": "04:20",
                "train_number": "01016",
                "departure_time": "19:00",
                "source_station": "Gorakhpur",
                "destination_station": "Lokmanyatilak (T)",
            },
            {
                "day": 1,
                "own": "WR",
                "frequency": "Bi Weekly",
                "schedules": ["TUE", "SAT"],
                "train_name": "BIWEEKLY SPL",
                "arrival_time": "11:15",
                "train_number": "09001",
                "departure_time": "05:30",
                "source_station": "Surat",
                "destination_station": "Mumbai Central",
            },
            {
                "day": 1,
                "own": "",
                "frequency": "1,2,3,4,5,6",
                "schedules": [],
                "train_name": "SIX DAYS SPL",
                "arrival_time": "20:00",
                "train_number": "09002",
                "departure_time": "08:00",
                "source_station": "Pune",
                "destination_station": "Nashik",
            },
        ]
        upload = SimpleUploadedFile(
            "trains.json",
            json.dumps(trains_payload).encode("utf-8"),
            content_type="application/json",
        )
        res = self.client.post("/api/admin/transport_hub/import-json/", {"file": upload})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["status"])
        self.assertEqual(data["summary"]["trains_created"], 3)
        self.assertEqual(data["summary"]["skipped"], 0)

        t1 = Trains.objects.get(train_no="01016")
        self.assertEqual(t1.from_station.station_name, "Gorakhpur")
        self.assertEqual(t1.to_station.station_name, "Lokmanyatilak (T)")
        self.assertEqual(t1.train_type, "CR")
        self.assertEqual(
            set(TrainOperatingDays.objects.filter(train=t1).values_list("day", flat=True)),
            {"MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"},
        )
        t1_stops = list(TrainStops.objects.filter(train=t1).order_by("stop_sequence"))
        self.assertEqual(len(t1_stops), 2)
        self.assertEqual(t1_stops[0].station.station_name, "Gorakhpur")
        self.assertEqual(t1_stops[0].departure_time.strftime("%H:%M"), "19:00")
        self.assertFalse(t1_stops[0].is_destination)
        self.assertEqual(t1_stops[1].station.station_name, "Lokmanyatilak (T)")
        self.assertEqual(t1_stops[1].arrival_time.strftime("%H:%M"), "04:20")
        self.assertEqual(t1_stops[1].day_count, 2)
        self.assertTrue(t1_stops[1].is_destination)

        t2 = Trains.objects.get(train_no="09001")
        self.assertEqual(
            set(TrainOperatingDays.objects.filter(train=t2).values_list("day", flat=True)),
            {"TUE", "SAT"},
        )

        t3 = Trains.objects.get(train_no="09002")
        self.assertEqual(
            set(TrainOperatingDays.objects.filter(train=t3).values_list("day", flat=True)),
            {"MON", "TUE", "WED", "THU", "FRI", "SAT"},
        )

    def test_import_train_name_index_with_paired_train_numbers(self):
        payload = {
            "train_name_index": [
                {
                    "train_name": "AC Double Decker Exp.",
                    "train_number": "12583/12584",
                    "from_station": "Lucknow Jn.",
                    "to_station": "Anand Vihar (T)",
                },
                {
                    "train_name": "Amravathi Exp",
                    "train_number": "12111/12112",
                    "from_station": "Chhatrapati Shivaji Maharaj (T)",
                    "to_station": "Amravati",
                },
            ]
        }
        upload = SimpleUploadedFile(
            "tr.json",
            json.dumps(payload).encode("utf-8"),
            content_type="application/json",
        )
        res = self.client.post("/api/admin/transport_hub/import-json/", {"file": upload})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["status"])
        self.assertEqual(data["summary"]["trains_created"], 4)
        self.assertEqual(data["summary"]["skipped"], 0)

        t_up = Trains.objects.get(train_no=12583)
        self.assertEqual(t_up.train_name, "AC Double Decker Exp.")
        self.assertEqual(t_up.from_station.station_name, "Lucknow Jn.")
        self.assertEqual(t_up.to_station.station_name, "Anand Vihar (T)")

        t_dn = Trains.objects.get(train_no=12584)
        self.assertEqual(t_dn.train_name, "AC Double Decker Exp.")
        self.assertEqual(t_dn.from_station.station_name, "Anand Vihar (T)")
        self.assertEqual(t_dn.to_station.station_name, "Lucknow Jn.")

    def test_import_skips_existing_train_number_and_inserts_subsequent_data(self):
        # Seed train 12583 beforehand
        s_from = Stations.objects.create(station_code="LKO", station_name="Lucknow Jn.")
        s_to = Stations.objects.create(station_code="ANVT", station_name="Anand Vihar (T)")
        Trains.objects.create(
            train_no=12583,
            train_name="ORIGINAL NAME",
            from_station=s_from,
            to_station=s_to,
        )

        payload = {
            "train_name_index": [
                {
                    "train_name": "SHOULD NOT OVERWRITE",
                    "train_number": "12583/12584",
                    "from_station": "Lucknow Jn.",
                    "to_station": "Anand Vihar (T)",
                },
                {
                    "train_name": "AC Exp",
                    "train_number": "12429/12430",
                    "from_station": "Lucknow",
                    "to_station": "New Delhi",
                },
            ]
        }
        upload = SimpleUploadedFile(
            "tr.json",
            json.dumps(payload).encode("utf-8"),
            content_type="application/json",
        )
        res = self.client.post("/api/admin/transport_hub/import-json/", {"file": upload})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["status"])
        self.assertEqual(data["summary"]["skipped"], 1)
        self.assertEqual(data["summary"]["trains_created"], 3)

        # Existing train 12583 preserved, while 12584, 12429, 12430 inserted
        self.assertEqual(Trains.objects.get(train_no=12583).train_name, "ORIGINAL NAME")
        self.assertTrue(Trains.objects.filter(train_no=12584).exists())
        self.assertTrue(Trains.objects.filter(train_no=12429).exists())
        self.assertTrue(Trains.objects.filter(train_no=12430).exists())
