import uuid
from pathlib import Path
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.templatetags.static import static

from .validators import ALLOWED_EXTENSIONS, validate_profile_picture


def profile_picture_upload_path(instance: 'Profile', filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        ext = '.png'
    return f'profile_pictures/{uuid.uuid4().hex}{ext}'


class WorkGroup(models.Model):
    name = models.CharField(max_length=150, unique=True)
    description = models.TextField(blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='owned_groups',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def __str__(self) -> str:
        return self.name

    def get_managers(self):
        return (
            self.members.select_related('user')
            .filter(role=Profile.Role.MANAGER)
            .order_by('user__username')
        )

    def get_regular_members(self):
        return (
            self.members.select_related('user')
            .filter(role=Profile.Role.MEMBER)
            .order_by('user__username')
        )

    @classmethod
    @transaction.atomic
    def create_with_admin(cls, *, name: str, description: str, admin_user) -> 'WorkGroup':
        admin_profile, _ = Profile.objects.select_for_update().get_or_create(user=admin_user)
        if not admin_profile.is_admin:
            raise PermissionDenied('Only platform administrators can create groups.')

        return cls.objects.create(
            name=name,
            description=description,
            owner=admin_user,
        )

    @transaction.atomic
    def assign_manager(self, user) -> 'Profile':
        target_profile, _ = Profile.objects.select_for_update().get_or_create(user=user)
        if target_profile.is_admin:
            raise ValidationError('Platform administrators cannot be assigned as group managers.')

        if target_profile.group_id == self.id:
            if target_profile.role == Profile.Role.MANAGER:
                raise ValidationError('This user is already a manager of this group.')
            target_profile.role = Profile.Role.MANAGER
            target_profile.save(update_fields=['role', 'updated_at'])
            return target_profile

        if target_profile.group_id is not None:
            raise ValidationError('This user already belongs to another group.')

        target_profile.group = self
        target_profile.role = Profile.Role.MANAGER
        target_profile.save(update_fields=['group', 'role', 'updated_at'])
        return target_profile

    @transaction.atomic
    def demote_manager(self, user) -> 'Profile':
        target_profile = Profile.objects.select_for_update().get(user=user)
        if target_profile.group_id != self.id or target_profile.role != Profile.Role.MANAGER:
            raise ValidationError('Selected user is not a manager of this group.')

        target_profile.role = Profile.Role.MEMBER
        target_profile.save(update_fields=['role', 'updated_at'])
        return target_profile

    @transaction.atomic
    def add_member(self, user) -> 'Profile':
        target_profile, _ = Profile.objects.select_for_update().get_or_create(user=user)
        if target_profile.is_admin:
            raise ValidationError('Platform administrators cannot be added as group members.')
        if target_profile.group_id is not None:
            raise ValidationError('This user already belongs to a group.')

        target_profile.group = self
        target_profile.role = Profile.Role.MEMBER
        target_profile.save(update_fields=['group', 'role', 'updated_at'])
        return target_profile

    @transaction.atomic
    def remove_member(self, user) -> 'Profile':
        target_profile = Profile.objects.select_for_update().get(user=user)
        if target_profile.group_id != self.id:
            raise ValidationError('User does not belong to this group.')

        target_profile.group = None
        if not target_profile.is_admin:
            target_profile.role = Profile.Role.NONE
        target_profile.save(update_fields=['group', 'role', 'updated_at'])
        return target_profile

    @transaction.atomic
    def delete(self, *args, **kwargs):
        member_profiles = list(Profile.objects.select_for_update().filter(group=self))
        for profile in member_profiles:
            profile.group = None
            if not profile.is_admin:
                profile.role = Profile.Role.NONE
            profile.save(update_fields=['group', 'role', 'updated_at'])
        return super().delete(*args, **kwargs)


class Profile(models.Model):
    class Role(models.TextChoices):
        NONE = 'none', 'None'
        ADMIN = 'admin', 'Admin'
        MEMBER = 'member', 'Member'
        MANAGER = 'manager', 'Manager'

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    group = models.ForeignKey(
        WorkGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='members',
    )
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.NONE,
    )
    profile_picture = models.ImageField(
        upload_to=profile_picture_upload_path,
        blank=True,
        null=True,
        validators=[validate_profile_picture],
    )
    bio = models.TextField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['user__username']

    def __str__(self) -> str:
        return f'{self.user.username} ({self.get_role_display()})'

    @property
    def is_admin(self) -> bool:
        return self.role == self.Role.ADMIN or bool(self.user.is_superuser)

    @property
    def get_profile_picture_url(self) -> str:
        if self.profile_picture and hasattr(self.profile_picture, 'url'):
            return self.profile_picture.url
        return static('account/img/default-avatar.svg')

    def remove_profile_picture(self) -> None:
        if self.profile_picture:
            old_picture = self.profile_picture
            self.profile_picture = None
            self.save(update_fields=['profile_picture', 'updated_at'])
            old_picture.delete(save=False)