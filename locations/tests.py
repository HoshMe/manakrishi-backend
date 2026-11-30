from django.test import TestCase
from .models import State, District, Mandal, Village


class LocationHierarchyTest(TestCase):
    def setUp(self):
        self.state = State.objects.create(name='Telangana', code='TS')
        self.district = District.objects.create(state=self.state, name='Warangal')
        self.mandal = Mandal.objects.create(district=self.district, name='Hanamkonda')
        self.village = Village.objects.create(mandal=self.mandal, name='Kazipet', pincode='506003')

    def test_hierarchy_created(self):
        self.assertEqual(self.village.mandal.district.state.name, 'Telangana')

    def test_duplicate_village_in_same_mandal_prevented(self):
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError):
            Village.objects.create(mandal=self.mandal, name='Kazipet')

    def test_same_village_name_different_mandal_allowed(self):
        mandal2 = Mandal.objects.create(district=self.district, name='Parkal')
        v2 = Village.objects.create(mandal=mandal2, name='Kazipet')
        self.assertNotEqual(self.village.id, v2.id)

    def test_states_api(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.credentials(HTTP_X_API_KEY='mk-dev-key-2024')
        res = client.get('/api/v2/locations/states/')
        self.assertEqual(res.status_code, 200)
        names = [s['name'] for s in res.data]
        self.assertIn('Telangana', names)

    def test_districts_filtered_by_state(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.credentials(HTTP_X_API_KEY='mk-dev-key-2024')
        res = client.get(f'/api/v2/locations/districts/?state_id={self.state.id}')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data), 1)
        self.assertEqual(res.data[0]['name'], 'Warangal')
