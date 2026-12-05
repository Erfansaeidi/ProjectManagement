import shutil
import tempfile
from io import BytesIO
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Profile, WorkGroup

User = get_user_model()
TEMP_MEDIA_ROOT = tempfile.mkdtemp()


def generate_test_image(name: str = 'avatar.png', fmt: str = 'PNG', size=(64, 64)) -> SimpleUploadedFile:
    buffer = BytesIO()
    image = Image.new('RGB', size, color=(40, 120, 200))
    image.save(buffer, format=fmt)
    buffer.seek(0)
    return SimpleUploadedFile(name, buffer.read(), content_type=f'image/{fmt.lower()}')


@override_settings(MEDIA_ROOT=TEMP_MEDIA_ROOT)
class AccountRoleGroupAndProfileTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TEMP_MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='ceo_admin',
            email='admin@example.com',
            password='StrongPassword123!',
        )
        self.admin_user.profile.role = Profile.Role.ADMIN
        self.admin_user.profile.save(update_fields=['role'])

        self.user_a = User.objects.create_user(username='alice', email='alice@example.com', password='StrongPassword123!')
        self.user_b = User.objects.create_user(username='bob', email='bob@example.com', password='StrongPassword123!')
        self.user_c = User.objects.create_user(username='charlie', email='charlie@example.com', password='StrongPassword123!')
        self.user_d = User.objects.create_user(username='diana', email='diana@example.com', password='StrongPassword123!')

    def test_new_user_receives_none_role_and_profile(self):
        self.assertEqual(self.user_a.profile.role, Profile.Role.NONE)
        self.assertIsNone(self.user_a.profile.group)

    def test_role_cannot_be_escalated_via_profile_edit_post(self):
        self.client.force_login(self.user_a)
        response = self.client.post(
            reverse('profile_edit'),
            data={
                'first_name': 'Alice',
                'last_name': 'Smith',
                'email': 'alice@example.com',
                'bio': 'Updated bio',
                'role': Profile.Role.ADMIN,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.user_a.profile.refresh_from_db()
        self.assertEqual(self.user_a.profile.role, Profile.Role.NONE)
        self.assertEqual(self.user_a.profile.bio, 'Updated bio')

    def test_profile_picture_upload_replace_and_remove(self):
        self.client.force_login(self.user_a)
        first_img = generate_test_image('first.png')
        self.client.post(
            reverse('profile_edit'),
            data={
                'first_name': 'Alice',
                'last_name': '',
                'email': 'alice@example.com',
                'bio': '',
                'profile_picture': first_img,
            },
        )
        self.user_a.profile.refresh_from_db()
        first_name = self.user_a.profile.profile_picture.name
        self.assertTrue(first_name.startswith('profile_pictures/'))
        self.assertNotIn('first.png', first_name)

        self.client.post(reverse('profile_picture_delete'))
        self.user_a.profile.refresh_from_db()
        self.assertFalse(bool(self.user_a.profile.profile_picture))

    def test_invalid_profile_picture_rejected(self):
        self.client.force_login(self.user_a)
        fake_img = SimpleUploadedFile('malware.png', b'not-an-image-content', content_type='image/png')
        response = self.client.post(
            reverse('profile_edit'),
            data={
                'first_name': 'Alice',
                'last_name': '',
                'email': 'alice@example.com',
                'bio': '',
                'profile_picture': fake_img,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.user_a.profile.refresh_from_db()
        self.assertFalse(bool(self.user_a.profile.profile_picture))

    def test_only_admin_can_create_multiple_groups(self):
        self.client.force_login(self.user_a)
        forbidden_resp = self.client.post(
            reverse('group_create'),
            data={'name': 'Unauthorized Team', 'description': 'Should fail'},
        )
        self.assertEqual(forbidden_resp.status_code, 403)
        self.assertEqual(WorkGroup.objects.count(), 0)

        self.client.force_login(self.admin_user)
        resp_1 = self.client.post(
            reverse('group_create'),
            data={'name': 'Alpha Team', 'description': 'First group'},
        )
        resp_2 = self.client.post(
            reverse('group_create'),
            data={'name': 'Beta Team', 'description': 'Second group'},
        )
        self.assertEqual(resp_1.status_code, 302)
        self.assertEqual(resp_2.status_code, 302)
        self.assertEqual(WorkGroup.objects.filter(owner=self.admin_user).count(), 2)
        self.admin_user.profile.refresh_from_db()
        self.assertEqual(self.admin_user.profile.role, Profile.Role.ADMIN)

    def test_admin_assigns_multiple_managers_and_adds_members_with_isolation(self):
        self.client.force_login(self.admin_user)
        self.client.post(reverse('group_create'), data={'name': 'Alpha Team', 'description': 'Core'})
        self.client.post(reverse('group_create'), data={'name': 'Beta Team', 'description': 'Ops'})

        alpha = WorkGroup.objects.get(name='Alpha Team')
        beta = WorkGroup.objects.get(name='Beta Team')

        # Admin assigns multiple managers to Alpha Team
        self.client.post(reverse('group_assign_manager', args=[alpha.id]), data={'username': 'alice'})
        self.client.post(reverse('group_assign_manager', args=[alpha.id]), data={'username': 'bob'})

        # Admin adds members to Alpha Team and Beta Team
        self.client.post(reverse('group_add_member_by_id', args=[alpha.id]), data={'username': 'charlie'})
        self.client.post(reverse('group_add_member_by_id', args=[beta.id]), data={'username': 'diana'})

        self.user_a.profile.refresh_from_db()
        self.user_b.profile.refresh_from_db()
        self.user_c.profile.refresh_from_db()
        self.user_d.profile.refresh_from_db()

        self.assertEqual(self.user_a.profile.role, Profile.Role.MANAGER)
        self.assertEqual(self.user_b.profile.role, Profile.Role.MANAGER)
        self.assertEqual(self.user_c.profile.role, Profile.Role.MEMBER)
        self.assertEqual(self.user_d.profile.role, Profile.Role.MEMBER)
        self.assertEqual(alpha.get_managers().count(), 2)

        # Same group member can view teammate profile
        self.client.force_login(self.user_c)
        allowed_resp = self.client.get(reverse('user_profile_detail', args=[self.user_a.id]))
        self.assertEqual(allowed_resp.status_code, 200)

        # User in Beta Team cannot access Alpha Team or view Alpha Team member profile
        self.client.force_login(self.user_d)
        forbidden_profile = self.client.get(reverse('user_profile_detail', args=[self.user_a.id]))
        self.assertEqual(forbidden_profile.status_code, 403)
        forbidden_group = self.client.get(reverse('group_detail_by_id', args=[alpha.id]))
        self.assertEqual(forbidden_group.status_code, 403)

        # Group manager cannot assign or demote other managers
        self.client.force_login(self.user_a)
        demote_attempt = self.client.post(
            reverse('group_demote_manager', args=[alpha.id, self.user_b.id])
        )
        self.assertEqual(demote_attempt.status_code, 403)