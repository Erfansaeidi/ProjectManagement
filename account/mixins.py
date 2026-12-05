from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from .models import Profile, WorkGroup


class UserProfileMixin(LoginRequiredMixin):
    def get_user_profile(self) -> Profile:
        profile, _ = Profile.objects.select_related('group', 'user').get_or_create(
            user=self.request.user
        )
        return profile

    def is_group_admin(self, group: WorkGroup, profile: Profile | None = None) -> bool:
        profile = profile or self.get_user_profile()
        return profile.is_admin and (
            group.owner_id == self.request.user.id or bool(self.request.user.is_superuser)
        )


class AdminRequiredMixin(UserProfileMixin):
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        profile = self.get_user_profile()
        if not profile.is_admin:
            raise PermissionDenied('Only platform administrators can perform this action.')
        return super().dispatch(request, *args, **kwargs)


class GroupAccessMixin(UserProfileMixin):
    def get_authorized_group(self) -> WorkGroup:
        profile = self.get_user_profile()
        group_id = self.kwargs.get('group_id')

        if group_id is not None:
            group = get_object_or_404(WorkGroup.objects.select_related('owner'), pk=group_id)
            if self.is_group_admin(group, profile):
                return group
            if profile.group_id == group.id:
                return group
            raise PermissionDenied('You do not have permission to access this group.')

        if profile.group is None:
            raise PermissionDenied('You do not belong to any group.')
        return profile.group


class AdminGroupRequiredMixin(AdminRequiredMixin, GroupAccessMixin):
    def get_admin_group(self) -> WorkGroup:
        group = self.get_authorized_group()
        if not self.is_group_admin(group):
            raise PermissionDenied('Only the administrator of this group can perform this action.')
        return group


class GroupManagementMixin(GroupAccessMixin):
    def get_managed_group(self) -> WorkGroup:
        group = self.get_authorized_group()
        profile = self.get_user_profile()
        if self.is_group_admin(group, profile):
            return group

        is_assigned_manager = (
            profile.group_id == group.id
            and profile.role == Profile.Role.MANAGER
        )
        if not is_assigned_manager:
            raise PermissionDenied('Only a group manager or administrator can perform this action.')
        return group


class SameGroupProfileAccessMixin(UserProfileMixin):
    def get_authorized_target_profile(self) -> Profile:
        target_profile = get_object_or_404(
            Profile.objects.select_related('user', 'group', 'group__owner'),
            user_id=self.kwargs['user_id'],
        )
        viewer_profile = self.get_user_profile()

        if target_profile.user_id == self.request.user.id:
            return target_profile

        if (
            viewer_profile.group_id is not None
            and viewer_profile.group_id == target_profile.group_id
        ):
            return target_profile

        if (
            viewer_profile.is_admin
            and target_profile.group is not None
            and self.is_group_admin(target_profile.group, viewer_profile)
        ):
            return target_profile

        raise PermissionDenied('You are not authorized to view profiles outside your group.')