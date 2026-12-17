"""Comprehensive end-to-end audit tests for the Centralized CMS Page Builder & Multi-Course Ecosystem."""

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from sfs.models import AllUsers
from .cms_models import (
    CmsCourse,
    CmsCourseModule,
    CmsCourseProjectItem,
    CmsLearningPathItem,
    CmsPage,
    CmsPageVersion,
    StudentCmsPageProgress,
)
from .ecosystem_models import MarketplaceProject, ProjectSubmission
from .models import AssessmentAttempt, CodingAssessment, Courses


class CentralizedCmsAuditTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = AllUsers.objects.create(
            user_id="audit_adm_1",
            email="audit_adm@skiltrix.test",
            username="audit_adm",
            name="Audit Admin",
            user_type="admin",
        )
        self.student1 = AllUsers.objects.create(
            user_id="audit_stu_1",
            email="audit_stu1@skiltrix.test",
            username="audit_stu1",
            name="Student One",
            user_type="user",
        )
        self.student2 = AllUsers.objects.create(
            user_id="audit_stu_2",
            email="audit_stu2@skiltrix.test",
            username="audit_stu2",
            name="Student Two",
            user_type="user",
        )

        self.c_csharp = CmsCourse.objects.create(
            course_id="audit_crs_csharp", title="C# Programming", slug="audit-csharp", status="published"
        )
        self.c_unity = CmsCourse.objects.create(
            course_id="audit_crs_unity", title="Game Development with Unity", slug="audit-unity", status="published"
        )
        self.c_dotnet = CmsCourse.objects.create(
            course_id="audit_crs_dotnet", title=".NET Development", slug="audit-dotnet", status="published"
        )

        self.m_csharp = CmsCourseModule.objects.create(
            course=self.c_csharp, title="C# Basics", sequence_number=1
        )
        self.m_unity = CmsCourseModule.objects.create(
            course=self.c_unity, title="Programming Foundations", sequence_number=1
        )
        self.m_dotnet = CmsCourseModule.objects.create(
            course=self.c_dotnet, title="Core C#", sequence_number=1
        )

        self.page = CmsPage.objects.create(
            page_id="audit_pg_vars",
            course=self.c_csharp,
            title="C# Variables and Data Types",
            slug="csharp-variables",
            url_path="/courses/audit-csharp/csharp-variables/",
            status="published",
            draft_html="<h1>Variables v1</h1><p>Initial content</p>",
        )

    def test_01_to_09_and_16_multi_course_mapping_lifecycle(self):
        self.client.force_authenticate(user=self.admin)

        # 1 & 2. Attach same CMS page to 3 courses
        r1 = self.client.post(
            f"/api/admin/cms/pages/{self.page.page_id}/attach/",
            {"course_id": self.c_csharp.course_id, "module_id": self.m_csharp.module_id},
            format="json",
        )
        r2 = self.client.post(
            f"/api/admin/cms/pages/{self.page.page_id}/attach/",
            {
                "course_id": self.c_unity.course_id,
                "module_id": self.m_unity.module_id,
                "display_title_override": "C# Variables for Unity",
                "is_required": True,
            },
            format="json",
        )
        r3 = self.client.post(
            f"/api/admin/cms/pages/{self.page.page_id}/attach/",
            {"course_id": self.c_dotnet.course_id, "module_id": self.m_dotnet.module_id, "is_required": False},
            format="json",
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r3.status_code, 200)

        # 16. Duplicate mapping prevention (with module AND with module=None)
        r_dup = self.client.post(
            f"/api/admin/cms/pages/{self.page.page_id}/attach/",
            {"course_id": self.c_unity.course_id, "module_id": self.m_unity.module_id},
            format="json",
        )
        self.assertEqual(r_dup.status_code, 409)

        r_nomod1 = self.client.post(
            f"/api/admin/cms/pages/{self.page.page_id}/attach/",
            {"course_id": self.c_dotnet.course_id},
            format="json",
        )
        r_nomod2 = self.client.post(
            f"/api/admin/cms/pages/{self.page.page_id}/attach/",
            {"course_id": self.c_dotnet.course_id},
            format="json",
        )
        self.assertEqual(r_nomod1.status_code, 200)
        self.assertEqual(r_nomod2.status_code, 409)

        # 2. Verify all 3 courses reference the same page_id
        for crs in (self.c_csharp, self.c_unity, self.c_dotnet):
            nav = self.client.get(f"/api/cms/navigation/{crs.slug}/").json()
            all_ids = [it["page_id"] for m in nav["modules"] for it in m["items"]]
            self.assertIn(self.page.page_id, all_ids)

        # 4. Verify display_title_override does not alter original page title
        nav_unity = self.client.get(f"/api/cms/navigation/{self.c_unity.slug}/").json()
        unity_item = nav_unity["modules"][0]["items"][0]
        self.assertEqual(unity_item["title"], "C# Variables for Unity")
        self.assertEqual(unity_item["original_title"], "C# Variables and Data Types")
        self.page.refresh_from_db()
        self.assertEqual(self.page.title, "C# Variables and Data Types")

        # 3 & 8. Edit original page -> appears in all courses + version history + rollback
        r_edit = self.client.put(
            f"/api/admin/cms/pages/{self.page.page_id}/",
            {"title": "C# Variables Updated", "content_html": "<h1>Variables v2</h1>"},
            format="json",
        )
        self.assertEqual(r_edit.status_code, 200)
        nav_dotnet = self.client.get(f"/api/cms/navigation/{self.c_dotnet.slug}/").json()
        self.assertEqual(nav_dotnet["modules"][0]["items"][0]["title"], "C# Variables Updated")

        r_edit2 = self.client.put(
            f"/api/admin/cms/pages/{self.page.page_id}/",
            {"title": "C# Variables v3", "content_html": "<h1>Variables v3</h1>"},
            format="json",
        )
        self.assertEqual(r_edit2.status_code, 200)
        vers = self.client.get(f"/api/admin/cms/pages/{self.page.page_id}/versions/").json()["versions"]
        self.assertGreaterEqual(len(vers), 2)
        v1 = [v for v in vers if v["title"] == "C# Variables Updated"][0]
        r_rb = self.client.post(
            f"/api/admin/cms/pages/{self.page.page_id}/rollback/",
            {"version_id": v1["version_id"]},
            format="json",
        )
        self.assertEqual(r_rb.status_code, 200)
        self.page.refresh_from_db()
        self.assertEqual(self.page.title, "C# Variables Updated")
        self.assertIn("Variables v2", self.page.draft_html)

        # 5. Detach from dotnet without affecting others
        dotnet_item_id = r3.json()["item"]["item_id"]
        r_det = self.client.delete(f"/api/admin/cms/learning-items/{dotnet_item_id}/")
        self.assertEqual(r_det.status_code, 200)
        self.assertTrue(CmsPage.objects.filter(page_id=self.page.page_id).exists())
        self.assertEqual(self.client.get(f"/api/cms/navigation/{self.c_unity.slug}/").status_code, 200)

        # 6. Deleting page in use is prevented (normal AND force=true)
        self.assertEqual(self.client.delete(f"/api/admin/cms/pages/{self.page.page_id}/").status_code, 409)
        self.assertEqual(self.client.delete(f"/api/admin/cms/pages/{self.page.page_id}/?force=true").status_code, 409)

        # 9. Duplicate page creates independent page
        r_dup_pg = self.client.post(f"/api/admin/cms/pages/{self.page.page_id}/duplicate/", {}, format="json")
        self.assertEqual(r_dup_pg.status_code, 200)
        copy_id = r_dup_pg.json()["page"]["page_id"]
        self.assertNotEqual(copy_id, self.page.page_id)
        self.client.put(
            f"/api/admin/cms/pages/{copy_id}/",
            {"title": "Independent Copy", "content_html": "<p>Copy only</p>"},
            format="json",
        )
        self.page.refresh_from_db()
        self.assertNotEqual(self.page.title, "Independent Copy")

        # 7. Soft archiving does not break course navigation & appears in archived filter
        r_arch = self.client.delete(f"/api/admin/cms/pages/{self.page.page_id}/?soft_archive=true")
        self.assertEqual(r_arch.status_code, 200)
        nav_after_arch = self.client.get(f"/api/cms/navigation/{self.c_unity.slug}/").json()
        self.assertTrue(nav_after_arch["status"])
        self.assertEqual(len(nav_after_arch["modules"][0]["items"]), 0)
        archived_list = self.client.get("/api/admin/cms/pages/?status=archived").json()["pages"]
        self.assertTrue(any(p["page_id"] == self.page.page_id for p in archived_list))

    def test_10_student_progress_isolation_and_security(self):
        # Unauthenticated cannot toggle progress
        r_anon = self.client.post(
            "/api/cms/progress/toggle/",
            {"course_id": self.c_csharp.course_id, "page_id": self.page.page_id},
            format="json",
        )
        self.assertEqual(r_anon.status_code, 401)

        # Student 1 toggles in C# only (and tries to spoof student2 user_id)
        self.client.force_authenticate(user=self.student1)
        r_s1 = self.client.post(
            "/api/cms/progress/toggle/",
            {
                "course_id": self.c_csharp.course_id,
                "page_id": self.page.page_id,
                "user_id": self.student2.user_id,
            },
            format="json",
        )
        self.assertEqual(r_s1.status_code, 200)
        self.assertTrue(
            StudentCmsPageProgress.objects.filter(
                user=self.student1, course=self.c_csharp, cms_page=self.page, is_completed=True
            ).exists()
        )
        self.assertFalse(
            StudentCmsPageProgress.objects.filter(
                user=self.student1, course=self.c_unity, cms_page=self.page, is_completed=True
            ).exists()
        )
        self.assertFalse(
            StudentCmsPageProgress.objects.filter(user=self.student2).exists()
        )

    def test_11_prerequisites_and_required_optional(self):
        self.client.force_authenticate(user=self.admin)
        page2 = CmsPage.objects.create(
            page_id="audit_pg_loops",
            course=self.c_csharp,
            title="C# Loops",
            slug="csharp-loops",
            url_path="/courses/audit-csharp/csharp-loops/",
            status="published",
        )
        r1 = self.client.post(
            f"/api/admin/cms/pages/{self.page.page_id}/attach/",
            {"course_id": self.c_unity.course_id, "module_id": self.m_unity.module_id, "is_required": True},
            format="json",
        ).json()
        r2 = self.client.post(
            f"/api/admin/cms/pages/{page2.page_id}/attach/",
            {
                "course_id": self.c_unity.course_id,
                "module_id": self.m_unity.module_id,
                "is_required": False,
                "prerequisite_item_ids": [r1["item"]["item_id"]],
            },
            format="json",
        ).json()
        self.assertTrue(r2["item"]["item_id"])
        nav = self.client.get(f"/api/cms/navigation/{self.c_unity.slug}/").json()
        items = nav["modules"][0]["items"]
        self.assertEqual(items[0]["is_required"], True)
        self.assertEqual(items[1]["is_required"], False)
        self.assertEqual(items[1]["prerequisite_item_ids"], [r1["item"]["item_id"]])

    def test_12_projects_and_assessments_independent(self):
        proj = MarketplaceProject.objects.create(
            project_id="audit_proj_1", title="2D Runner", slug="2d-runner", is_published=True
        )
        sub = ProjectSubmission.objects.create(
            user=self.student1, project=proj, github_url="https://github.com/example/runner"
        )
        assess = CodingAssessment.objects.create(assessment_id="audit_ass_1", title="C# Quiz", slug="audit-c-sharp-quiz")
        att = AssessmentAttempt.objects.create(
            attempt_id="audit_att_1", assessment=assess, user=self.student1, total_score=90.0, expires_at=timezone.now()
        )
        self.assertEqual(ProjectSubmission.objects.filter(project=proj, user=self.student1).count(), 1)
        self.assertEqual(AssessmentAttempt.objects.filter(assessment=assess, user=self.student1).first().total_score, 90.0)
        self.assertEqual(sub.github_url, "https://github.com/example/runner")
        self.assertEqual(att.attempt_id, "audit_att_1")

    def test_13_and_14_permissions_and_draft_visibility(self):
        draft_page = CmsPage.objects.create(
            page_id="audit_pg_draft",
            course=self.c_csharp,
            title="Secret Draft Page",
            slug="secret-draft",
            url_path="/courses/audit-csharp/secret-draft/",
            status="draft",
            draft_html="<p>Draft only</p>",
        )
        # Anonymous cannot mutate
        self.client.force_authenticate(user=None)
        self.assertEqual(
            self.client.post("/api/admin/cms/pages/", {"course_id": self.c_csharp.course_id, "title": "Hack"}, format="json").status_code,
            401,
        )
        self.assertEqual(
            self.client.put(f"/api/admin/cms/pages/{self.page.page_id}/", {"title": "Hacked"}, format="json").status_code,
            401,
        )
        self.assertEqual(self.client.delete(f"/api/admin/cms/pages/{self.page.page_id}/").status_code, 401)

        # Student cannot mutate
        self.client.force_authenticate(user=self.student1)
        self.assertEqual(
            self.client.post("/api/admin/cms/pages/", {"course_id": self.c_csharp.course_id, "title": "Hack"}, format="json").status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/admin/cms/pages/{self.page.page_id}/publish/", {}, format="json").status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/admin/cms/pages/{self.page.page_id}/duplicate/", {}, format="json").status_code,
            403,
        )

        # Student cannot see draft pages in public GET
        r_pub_detail = self.client.get(f"/api/cms/pages/{draft_page.page_id}/")
        self.assertEqual(r_pub_detail.status_code, 404)
        r_pub_nav = self.client.get(f"/api/cms/navigation/{self.c_csharp.slug}/").json()
        tree_ids = [n["page_id"] for n in r_pub_nav["tree"]]
        self.assertIn(self.page.page_id, tree_ids)
        self.assertNotIn(draft_page.page_id, tree_ids)

        # Admin CAN see draft pages
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(self.client.get(f"/api/admin/cms/pages/{draft_page.page_id}/").status_code, 200)

    def test_15_legacy_direct_course_pages_still_work(self):
        legacy_course = CmsCourse.objects.create(
            course_id="audit_legacy_cms", title="Legacy Course", slug="audit-legacy", status="published"
        )
        CmsPage.objects.create(
            page_id="audit_legacy_p1",
            course=legacy_course,
            title="Legacy Lesson 1",
            slug="legacy-lesson-1",
            url_path="/courses/audit-legacy/legacy-lesson-1/",
            status="published",
        )
        nav = self.client.get(f"/api/cms/navigation/{legacy_course.slug}/").json()
        self.assertTrue(nav["status"])
        self.assertEqual(len(nav["tree"]), 1)
        self.assertEqual(nav["tree"][0]["page_id"], "audit_legacy_p1")


class MandatoryReuseAcceptanceTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = AllUsers.objects.create(
            user_id="reuse_adm_1",
            email="reuse_adm@skiltrix.test",
            username="reuse_adm",
            name="Reuse Admin",
            user_type="admin",
        )
        self.student = AllUsers.objects.create(
            user_id="reuse_stu_1",
            email="reuse_stu@skiltrix.test",
            username="reuse_stu",
            name="Reuse Student",
            user_type="user",
        )
        self.c_csharp = CmsCourse.objects.create(
            course_id="reuse_crs_csharp", title="C# Programming", slug="reuse-csharp", status="published"
        )
        self.c_game = CmsCourse.objects.create(
            course_id="reuse_crs_game", title="Game Development with Unity", slug="reuse-game", status="published"
        )
        self.c_dotnet = CmsCourse.objects.create(
            course_id="reuse_crs_dotnet", title=".NET Development", slug="reuse-dotnet", status="published"
        )
        self.f_prog = CmsCourseModule.objects.create(course=self.c_game, title="Programming", sequence_number=1)
        self.f_proj = CmsCourseModule.objects.create(course=self.c_game, title="Projects", sequence_number=2)

    def test_add_existing_page_and_project_never_duplicate_records(self):
        self.client.force_authenticate(user=self.admin)

        # 1. Create one CMS page. Record its ID.
        r_create = self.client.post(
            "/api/admin/cms/pages/",
            {"course_id": self.c_csharp.course_id, "title": "C# Variables"},
            format="json",
        )
        self.assertEqual(r_create.status_code, 200)
        original_page_id = r_create.json()["page"]["page_id"]
        CmsPage.objects.filter(page_id=original_page_id).update(status="published")
        page_count_before = CmsPage.objects.count()

        # 2. Add it to Game Development -> Programming folder using Add Existing Page
        r_add_game = self.client.post(
            f"/api/admin/cms/courses/{self.c_game.course_id}/attach-pages/",
            {"page_ids": [original_page_id], "module_id": self.f_prog.module_id},
            format="json",
        )
        self.assertEqual(r_add_game.status_code, 200)
        self.assertEqual(r_add_game.json()["added_count"], 1)

        # 3 & 4. CMS page count has NOT increased & original ID is referenced
        self.assertEqual(CmsPage.objects.count(), page_count_before)
        self.assertTrue(
            CmsLearningPathItem.objects.filter(
                course=self.c_game, module=self.f_prog, cms_page_id=original_page_id
            ).exists()
        )

        # 5 & 6. Add the same page to .NET Development & verify both courses use the same CMS page
        r_add_dotnet = self.client.post(
            f"/api/admin/cms/courses/{self.c_dotnet.course_id}/attach-pages/",
            {"page_ids": [original_page_id]},
            format="json",
        )
        self.assertEqual(r_add_dotnet.status_code, 200)
        self.assertEqual(CmsPage.objects.count(), page_count_before)

        # Move to General and back to folder
        game_item_id = r_add_game.json()["items"][0]["item_id"]
        r_move = self.client.post(
            f"/api/admin/cms/learning-items/{game_item_id}/move/",
            {"module_id": ""},
            format="json",
        )
        self.assertEqual(r_move.status_code, 200)

        # 7 & 8. Remove from Game Development; verify .NET Development & original CmsPage remain intact
        r_rem = self.client.delete(f"/api/admin/cms/learning-items/{game_item_id}/")
        self.assertEqual(r_rem.status_code, 200)
        self.assertFalse(CmsLearningPathItem.objects.filter(course=self.c_game, cms_page_id=original_page_id).exists())
        self.assertTrue(CmsLearningPathItem.objects.filter(course=self.c_dotnet, cms_page_id=original_page_id).exists())
        self.assertTrue(CmsPage.objects.filter(page_id=original_page_id).exists())

        # 9 & 10. Repeat with an existing MarketplaceProject + ProjectSubmission
        proj = MarketplaceProject.objects.create(
            project_id="reuse_proj_1", title="2D Platformer", slug="reuse-2d-platformer", is_published=True
        )
        sub = ProjectSubmission.objects.create(
            user=self.student, project=proj, github_url="https://github.com/test/platformer"
        )
        proj_count_before = MarketplaceProject.objects.count()

        r_p1 = self.client.post(
            f"/api/admin/cms/courses/{self.c_game.course_id}/attach-projects/",
            {"project_ids": [proj.project_id], "module_id": self.f_proj.module_id},
            format="json",
        )
        r_p2 = self.client.post(
            f"/api/admin/cms/courses/{self.c_dotnet.course_id}/attach-projects/",
            {"project_ids": [proj.project_id]},
            format="json",
        )
        self.assertEqual(r_p1.status_code, 200)
        self.assertEqual(r_p2.status_code, 200)
        self.assertEqual(MarketplaceProject.objects.count(), proj_count_before)

        # Remove project from Game Development; verify .NET, original project, and submission stay intact
        game_proj_item_id = r_p1.json()["items"][0]["item_id"]
        r_prem = self.client.delete(f"/api/admin/cms/project-items/{game_proj_item_id}/")
        self.assertEqual(r_prem.status_code, 200)
        self.assertFalse(CmsCourseProjectItem.objects.filter(course=self.c_game, project=proj).exists())
        self.assertTrue(CmsCourseProjectItem.objects.filter(course=self.c_dotnet, project=proj).exists())
        self.assertTrue(MarketplaceProject.objects.filter(project_id=proj.project_id).exists())
        self.assertEqual(ProjectSubmission.objects.filter(project=proj, user=self.student).first().submission_id, sub.submission_id)
