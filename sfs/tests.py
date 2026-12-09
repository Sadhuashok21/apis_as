import json
from django.test import TestCase
from django.utils import timezone
from sfs.models import AllUsers, BP


class SFSAdminPositionTests(TestCase):
    def setUp(self):
        self.user = AllUsers.objects.create(
            username="sfs_creator",
            name="SFS Creator",
            email="creator@sfs.test",
            platform="web",
            platform_name="sfs",
            type="user",
            user_id="usr_sfs_1",
            ip="127.0.0.1",
        )
        now = timezone.now()
        self.bp_a = BP.objects.create(
            bp_id="bp_a",
            name="Blueprint Alpha",
            image="a.webp",
            zipfiles="",
            sfs_link="https://sharing.spaceflightsimulator.app/a",
            type="blueprint",
            status="approved",
            ip="127.0.0.1",
            description="A",
            time=now,
            user=self.user,
            position=0,
        )
        self.bp_b = BP.objects.create(
            bp_id="bp_b",
            name="Blueprint Beta",
            image="b.webp",
            zipfiles="",
            sfs_link="https://sharing.spaceflightsimulator.app/b",
            type="blueprint",
            status="approved",
            ip="127.0.0.1",
            description="B",
            time=now,
            user=self.user,
            position=2,
        )
        self.bp_c = BP.objects.create(
            bp_id="bp_c",
            name="Blueprint Gamma",
            image="c.webp",
            zipfiles="",
            sfs_link="https://sharing.spaceflightsimulator.app/c",
            type="blueprint",
            status="approved",
            ip="127.0.0.1",
            description="C",
            time=now,
            user=self.user,
            position=1,
        )
        self.planet_1 = BP.objects.create(
            bp_id="pla_1",
            name="Mars Pack",
            image="mars.webp",
            zipfiles="mars.zip",
            sfs_link="",
            type="planet",
            status="approved",
            ip="127.0.0.1",
            description="Mars",
            time=now,
            user=self.user,
            position=0,
        )
        self.planet_2 = BP.objects.create(
            bp_id="pla_2",
            name="Jupiter Pack",
            image="jup.webp",
            zipfiles="jup.zip",
            sfs_link="",
            type="planet",
            status="approved",
            ip="127.0.0.1",
            description="Jupiter",
            time=now,
            user=self.user,
            position=1,
        )
        self.mod_1 = BP.objects.create(
            bp_id="mod_1",
            name="Part Editor Mod",
            image="mod1.webp",
            zipfiles="mod1.zip",
            sfs_link="",
            type="mod",
            status="approved",
            ip="127.0.0.1",
            description="Mod 1",
            time=now,
            user=self.user,
            position=3,
        )
        self.mod_2 = BP.objects.create(
            bp_id="mod_2",
            name="Telemetry Mod",
            image="mod2.webp",
            zipfiles="mod2.zip",
            sfs_link="",
            type="mod",
            status="approved",
            ip="127.0.0.1",
            description="Mod 2",
            time=now,
            user=self.user,
            position=1,
        )

    def test_admin_blueprints_planets_mods_ordered_by_position(self):
        bp_res = self.client.get("/api/admin/blueprints/?type=blueprint")
        self.assertEqual(bp_res.status_code, 200)
        bp_ids = [b["bp_id"] for b in bp_res.json()["blueprints"]]
        self.assertEqual(bp_ids, ["bp_c", "bp_b", "bp_a"])

        pla_res = self.client.get("/api/admin/blueprints/?type=planet")
        self.assertEqual(pla_res.status_code, 200)
        pla_ids = [b["bp_id"] for b in pla_res.json()["blueprints"]]
        self.assertEqual(pla_ids, ["pla_2", "pla_1"])

        mod_res = self.client.get("/api/admin/blueprints/?type=mod")
        self.assertEqual(mod_res.status_code, 200)
        mod_ids = [b["bp_id"] for b in mod_res.json()["blueprints"]]
        self.assertEqual(mod_ids, ["mod_2", "mod_1"])

    def test_admin_patch_position_reorders_content(self):
        patch_res = self.client.patch(
            f"/api/admin/blueprints/{self.bp_a.bp_id}/",
            data=json.dumps({"position": 1}),
            content_type="application/json",
        )
        self.assertEqual(patch_res.status_code, 200)
        self.bp_a.refresh_from_db()
        self.assertEqual(self.bp_a.position, 1)

        detail_res = self.client.get(f"/api/admin/blueprints/{self.bp_a.bp_id}/")
        self.assertEqual(detail_res.status_code, 200)
        self.assertEqual(detail_res.json()["blueprint"]["position"], 1)
