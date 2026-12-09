import json
from django.test import TestCase


class PostUploadEndpointTests(TestCase):
    def test_upload_post_json_returns_201(self):
        payload = {
            "title": "System Design Caching",
            "content": "Write-through vs write-behind cache patterns.",
            "author_email": "sde@amazon.test",
        }
        res = self.client.post(
            "/api/posts/",
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 201)
        data = res.json()
        self.assertTrue(data.get("status"))
        self.assertEqual(data["post"]["title"], payload["title"])
        self.assertEqual(data["post"]["slug"], "system-design-caching")

    def test_blank_title_returns_400(self):
        res = self.client.post(
            "/api/posts/",
            data=json.dumps({"title": "   ", "content": "Valid body"}),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertFalse(res.json().get("status"))
