from django.test import TestCase
from .models import SuperashokItem

class SuperashokModelTest(TestCase):
    def test_create_item(self):
        item = SuperashokItem.objects.create(name="Test Item")
        self.assertEqual(item.name, "Test Item")
