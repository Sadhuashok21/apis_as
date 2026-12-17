from django.test import TestCase
from rest_framework.test import APIClient
from sfs.models import AllUsers

from .ecosystem_models import (
    CourseEcosystemMeta,
    LearningPath,
    LearningPathStage,
    MarketplaceProject,
    Technology,
)
from .models import CourseEnrollments, Courses


class EcosystemModuleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = AllUsers.objects.create(
            user_id="eco_adm_1", email="eco_adm@skiltrix.test", username="eco_adm", name="Eco Admin", user_type="admin"
        )
        self.student = AllUsers.objects.create(
            user_id="eco_stu_1", email="eco_stu@skiltrix.test", username="eco_stu", name="Eco Student", user_type="user"
        )
        self.csharp = Courses.objects.create(course_id="crs_eco_cs", name="C# Programming", user=self.admin, type="beginner")
        self.unity = Courses.objects.create(course_id="crs_eco_unity", name="Unity Game Development", user=self.admin, type="intermediate")
        self.proj_course = Courses.objects.create(course_id="crs_eco_proj", name="2D Platformer Project", user=self.admin, type="intermediate")

    def test_ecosystem_separation_relationships_and_recommendations(self):
        # Mark proj_course as project course -> excluded from /courses/ catalog
        self.client.force_authenticate(user=self.admin)
        r_meta = self.client.patch(
            f"/apps/skiltrix/api/ecosystem/courses/{self.proj_course.course_id}/",
            {"is_project_course": True},
            format="json",
        )
        self.assertEqual(r_meta.status_code, 200)

        r_courses = self.client.get("/apps/skiltrix/api/courses/")
        self.assertEqual(r_courses.status_code, 200)
        raw_courses = r_courses.json()
        courses_list = raw_courses.get("results", raw_courses) if isinstance(raw_courses, dict) else raw_courses
        course_ids = {c["course_id"] for c in courses_list}
        self.assertIn(self.csharp.course_id, course_ids)
        self.assertNotIn(self.proj_course.course_id, course_ids)

        # Create technologies, learning path, and project
        t_cs = self.client.post(
            "/apps/skiltrix/api/ecosystem/technologies/",
            {"name": "C#", "category": "Language"},
            format="json",
        ).json()["technology"]
        t_unity = self.client.post(
            "/apps/skiltrix/api/ecosystem/technologies/",
            {"name": "Unity", "category": "Platform", "prerequisite_ids": [t_cs["tech_id"]]},
            format="json",
        ).json()["technology"]

        # Link C# -> Unity recommendation
        self.client.patch(
            f"/apps/skiltrix/api/ecosystem/courses/{self.csharp.course_id}/",
            {"tech_ids": [t_cs["tech_id"]], "next_course_ids": [self.unity.course_id]},
            format="json",
        )
        self.client.patch(
            f"/apps/skiltrix/api/ecosystem/courses/{self.unity.course_id}/",
            {"tech_ids": [t_unity["tech_id"]], "prerequisite_ids": [self.csharp.course_id]},
            format="json",
        )

        # Create Learning Path
        r_lp = self.client.post(
            "/apps/skiltrix/api/ecosystem/learning-paths/",
            {
                "title": "C# to Game Development",
                "category": "Game Development",
                "tech_ids": [t_cs["tech_id"], t_unity["tech_id"]],
                "stages": [
                    {"stage_order": 1, "title": "C# Programming", "course_id": self.csharp.course_id, "tech_id": t_cs["tech_id"]},
                    {"stage_order": 2, "title": "Unity Fundamentals", "course_id": self.unity.course_id, "tech_id": t_unity["tech_id"]},
                ],
            },
            format="json",
        )
        self.assertEqual(r_lp.status_code, 201)

        # Create Marketplace Project
        r_proj = self.client.post(
            "/apps/skiltrix/api/ecosystem/projects/",
            {
                "title": "2D Platformer Game",
                "category": "Game Development",
                "difficulty": "intermediate",
                "tech_ids": [t_cs["tech_id"], t_unity["tech_id"]],
                "course_ids": [self.csharp.course_id],
                "implementation_steps": ["Setup player controller", "Add collisions"],
            },
            format="json",
        )
        self.assertEqual(r_proj.status_code, 201)
        proj_id = r_proj.json()["project"]["project_id"]

        # Student completes C# -> gets recommendation for Unity & 2D Platformer Project
        CourseEnrollments.objects.create(user=self.student, course=self.csharp, progress_percent=100.0)
        self.client.force_authenticate(user=self.student)
        r_rec = self.client.get("/apps/skiltrix/api/ecosystem/recommendations/")
        self.assertEqual(r_rec.status_code, 200)
        rec_data = r_rec.json()
        self.assertTrue(any(c["recommended_course_id"] == self.unity.course_id for c in rec_data["celebrations"]))
        self.assertTrue(any(p["project_id"] == proj_id for p in rec_data["recommended_projects"]))

        # Student submits project GitHub URL
        r_sub = self.client.post(
            f"/apps/skiltrix/api/ecosystem/projects/{proj_id}/submit/",
            {"github_url": "https://github.com/student/platformer", "mark_completed": True},
            format="json",
        )
        self.assertEqual(r_sub.status_code, 200)
        self.assertEqual(r_sub.json()["submission"]["status"], "completed")


class CentralizedMultiCourseCmsTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = AllUsers.objects.create(
            user_id="cms_adm_1", email="cms_adm@skiltrix.test", username="cms_adm", name="CMS Admin", user_type="admin"
        )
        self.student = AllUsers.objects.create(
            user_id="cms_stu_1", email="cms_stu@skiltrix.test", username="cms_stu", name="CMS Student", user_type="user"
        )

    def test_single_cms_page_mapped_to_multiple_courses_versions_and_progress(self):
        from .cms_models import CmsCourse, CmsPage, StudentCmsPageProgress

        csharp_cms = CmsCourse.objects.create(course_id="cms_cs", title="C# Programming", slug="csharp-programming")
        unity_cms = CmsCourse.objects.create(course_id="cms_unity", title="Game Development with Unity", slug="game-dev-unity")

        page = CmsPage.objects.create(
            page_id="PAGE_CSHARP_001",
            course=csharp_cms,
            title="C# Variables and Data Types",
            slug="csharp-variables",
            url_path="/courses/csharp-programming/csharp-variables/",
            file_path="",
            css_path="",
            draft_html="<p>Variables store values in C#.</p>",
            status="published",
        )

        # Create Module in Game Development course and attach the SAME CmsPage
        self.client.force_authenticate(user=self.admin)
        r_mod = self.client.post(
            f"/api/admin/cms/courses/{unity_cms.course_id}/modules/",
            {"title": "Programming Foundations", "sequence_number": 1},
            format="json",
        )
        self.assertEqual(r_mod.status_code, 200)
        mod_id = r_mod.json()["module"]["module_id"]

        r_att = self.client.post(
            f"/api/admin/cms/pages/{page.page_id}/attach/",
            {"course_id": unity_cms.course_id, "module_id": mod_id},
            format="json",
        )
        self.assertEqual(r_att.status_code, 200)

        # Duplicate mapping prevented (409)
        r_dup_map = self.client.post(
            f"/api/admin/cms/pages/{page.page_id}/attach/",
            {"course_id": unity_cms.course_id, "module_id": mod_id},
            format="json",
        )
        self.assertEqual(r_dup_map.status_code, 409)

        # Where Used lists Game Development -> Programming Foundations
        r_usage = self.client.get(f"/api/admin/cms/pages/{page.page_id}/usage/")
        self.assertEqual(r_usage.status_code, 200)
        self.assertEqual(len(r_usage.json()["usage"]), 1)
        self.assertEqual(r_usage.json()["usage"][0]["course_id"], unity_cms.course_id)

        # Navigation tree for Unity includes the shared page under Module 1
        r_nav = self.client.get(f"/api/admin/cms/navigation/{unity_cms.slug}/")
        self.assertEqual(r_nav.status_code, 200)
        self.assertEqual(r_nav.json()["modules"][0]["items"][0]["page_id"], page.page_id)

        # Safe delete blocks deletion while referenced (409)
        r_del = self.client.delete(f"/api/admin/cms/pages/{page.page_id}/")
        self.assertEqual(r_del.status_code, 409)
        self.assertTrue(r_del.json()["in_use"])

        # Version history & rollback
        self.client.patch(
            f"/api/admin/cms/pages/{page.page_id}/",
            {"title": "C# Variables v2", "content_html": "<p>Updated v2</p>"},
            format="json",
        )
        r_vers = self.client.get(f"/api/admin/cms/pages/{page.page_id}/versions/")
        self.assertGreaterEqual(len(r_vers.json()["versions"]), 1)

        # Explicit Duplicate creates independent page
        r_copy = self.client.post(f"/api/admin/cms/pages/{page.page_id}/duplicate/", {}, format="json")
        self.assertEqual(r_copy.status_code, 200)
        self.assertNotEqual(r_copy.json()["page"]["page_id"], page.page_id)

        # Independent Student Progress per course
        self.client.force_authenticate(user=self.student)
        self.client.post(
            "/api/admin/cms/progress/toggle/",
            {"course_id": csharp_cms.course_id, "page_id": page.page_id},
            format="json",
        )
        self.assertTrue(StudentCmsPageProgress.objects.filter(user=self.student, course=csharp_cms, cms_page=page, is_completed=True).exists())
        self.assertFalse(StudentCmsPageProgress.objects.filter(user=self.student, course=unity_cms, cms_page=page, is_completed=True).exists())

