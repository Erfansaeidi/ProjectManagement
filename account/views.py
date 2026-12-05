from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
)

from .forms import (
    AddGroupMemberForm,
    AssignGroupManagerForm,
    ProfileUpdateForm,
    SignUpForm,
    WorkGroupForm,
)
from .mixins import (
    AdminGroupRequiredMixin,
    AdminRequiredMixin,
    GroupAccessMixin,
    GroupManagementMixin,
    SameGroupProfileAccessMixin,
    UserProfileMixin,
)
from .models import Profile, WorkGroup

User = get_user_model()


class HomeView(TemplateView):
    template_name = 'home.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.request.user.is_authenticated:
            profile, _ = Profile.objects.select_related('group').get_or_create(
                user=self.request.user
            )
            context['profile'] = profile
            if profile.is_admin:
                qs = (
                    WorkGroup.objects.all()
                    if self.request.user.is_superuser
                    else WorkGroup.objects.filter(owner=self.request.user)
                )
                context['admin_groups'] = qs.prefetch_related('members__user')[:5]
                context['admin_group_count'] = qs.count()
        return context


class SignUpView(CreateView):
    form_class = SignUpForm
    success_url = reverse_lazy('login')
    template_name = 'registration/signup.html'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect('home')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, 'Account created successfully. You can now log in.')
        return response


class MyProfileDetailView(UserProfileMixin, DetailView):
    model = Profile
    template_name = 'account/profile_detail.html'
    context_object_name = 'profile'

    def get_object(self, queryset=None) -> Profile:
        return self.get_user_profile()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['is_own_profile'] = True
        return context


class UserProfileDetailView(SameGroupProfileAccessMixin, DetailView):
    model = Profile
    template_name = 'account/profile_detail.html'
    context_object_name = 'profile'

    def get_object(self, queryset=None) -> Profile:
        return self.get_authorized_target_profile()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['is_own_profile'] = self.object.user_id == self.request.user.id
        return context


class ProfileUpdateView(UserProfileMixin, UpdateView):
    model = Profile
    form_class = ProfileUpdateForm
    template_name = 'account/profile_form.html'
    success_url = reverse_lazy('my_profile')

    def get_object(self, queryset=None) -> Profile:
        return self.get_user_profile()

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, 'Profile updated successfully.')
        return response


class ProfilePictureDeleteView(UserProfileMixin, View):
    def post(self, request, *args, **kwargs):
        profile = self.get_user_profile()
        if profile.profile_picture:
            profile.remove_profile_picture()
            messages.success(request, 'Profile picture removed.')
        return redirect('profile_edit')


class WorkGroupListView(AdminRequiredMixin, ListView):
    model = WorkGroup
    template_name = 'account/group_list.html'
    context_object_name = 'groups'

    def get_queryset(self):
        qs = (
            WorkGroup.objects.all()
            if self.request.user.is_superuser
            else WorkGroup.objects.filter(owner=self.request.user)
        )
        return qs.select_related('owner').prefetch_related('members__user').annotate(
            manager_count=Count('members', filter=Q(members__role=Profile.Role.MANAGER)),
            member_count=Count('members', filter=Q(members__role=Profile.Role.MEMBER)),
        )


class WorkGroupCreateView(AdminRequiredMixin, CreateView):
    model = WorkGroup
    form_class = WorkGroupForm
    template_name = 'account/group_form.html'

    def form_valid(self, form):
        try:
            self.object = WorkGroup.create_with_admin(
                name=form.cleaned_data['name'],
                description=form.cleaned_data['description'],
                admin_user=self.request.user,
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)

        messages.success(self.request, f'Group "{self.object.name}" created successfully.')
        return redirect('group_detail_by_id', group_id=self.object.id)


class WorkGroupDetailView(GroupAccessMixin, DetailView):
    model = WorkGroup
    template_name = 'account/group_detail.html'
    context_object_name = 'group'

    def get(self, request, *args, **kwargs):
        profile = self.get_user_profile()
        if 'group_id' not in self.kwargs and profile.is_admin:
            return redirect('group_list')
        return super().get(request, *args, **kwargs)

    def get_object(self, queryset=None) -> WorkGroup:
        return self.get_authorized_group()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_user_profile()
        is_admin = self.is_group_admin(self.object, profile)
        is_assigned_manager = (
            profile.group_id == self.object.id
            and profile.role == Profile.Role.MANAGER
        )
        can_manage = is_admin or is_assigned_manager

        context['is_admin'] = is_admin
        context['is_assigned_manager'] = is_assigned_manager
        context['can_manage'] = can_manage
        context['managers'] = self.object.get_managers()
        context['regular_members'] = self.object.get_regular_members()

        if can_manage:
            context['add_member_form'] = AddGroupMemberForm()
        if is_admin:
            context['assign_manager_form'] = AssignGroupManagerForm(group=self.object)
        return context


class WorkGroupUpdateView(GroupManagementMixin, UpdateView):
    model = WorkGroup
    form_class = WorkGroupForm
    template_name = 'account/group_form.html'

    def get_object(self, queryset=None) -> WorkGroup:
        return self.get_managed_group()

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, 'Group details updated.')
        return response

    def get_success_url(self):
        return reverse('group_detail_by_id', kwargs={'group_id': self.object.id})


class WorkGroupDeleteView(AdminGroupRequiredMixin, DeleteView):
    model = WorkGroup
    template_name = 'account/group_confirm_delete.html'
    success_url = reverse_lazy('group_list')
    context_object_name = 'group'

    def get_object(self, queryset=None) -> WorkGroup:
        return self.get_admin_group()

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, 'Group deleted and all users detached.')
        return response


class WorkGroupAssignManagerView(AdminGroupRequiredMixin, FormView):
    form_class = AssignGroupManagerForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['group'] = self.get_admin_group()
        return kwargs

    def get(self, request, group_id: int, *args, **kwargs):
        return redirect('group_detail_by_id', group_id=group_id)

    def form_valid(self, form):
        group = self.get_admin_group()
        target_user = form.cleaned_data['username']
        try:
            group.assign_manager(target_user)
            messages.success(
                self.request,
                f'{target_user.username} assigned as Manager of {group.name}.',
            )
        except ValidationError as exc:
            messages.error(self.request, exc.message)
        return redirect('group_detail_by_id', group_id=group.id)

    def form_invalid(self, form):
        for errors in form.errors.values():
            for error in errors:
                messages.error(self.request, error)
        return redirect('group_detail_by_id', group_id=self.kwargs['group_id'])


class WorkGroupPromoteManagerView(AdminGroupRequiredMixin, View):
    def post(self, request, group_id: int, user_id: int, *args, **kwargs):
        group = self.get_admin_group()
        target_user = get_object_or_404(User, pk=user_id)
        try:
            group.assign_manager(target_user)
            messages.success(request, f'{target_user.username} promoted to Manager.')
        except ValidationError as exc:
            messages.error(request, exc.message)
        return redirect('group_detail_by_id', group_id=group.id)


class WorkGroupDemoteManagerView(AdminGroupRequiredMixin, View):
    def post(self, request, group_id: int, user_id: int, *args, **kwargs):
        group = self.get_admin_group()
        target_user = get_object_or_404(User, pk=user_id)
        try:
            group.demote_manager(target_user)
            messages.success(request, f'{target_user.username} changed to Member.')
        except ValidationError as exc:
            messages.error(request, exc.message)
        return redirect('group_detail_by_id', group_id=group.id)


class WorkGroupAddMemberView(GroupManagementMixin, FormView):
    form_class = AddGroupMemberForm

    def get(self, request, *args, **kwargs):
        group = self.get_managed_group()
        return redirect('group_detail_by_id', group_id=group.id)

    def form_valid(self, form):
        group = self.get_managed_group()
        target_user = form.cleaned_data['username']
        try:
            group.add_member(target_user)
            messages.success(
                self.request,
                f'{target_user.username} added to {group.name} as Member.',
            )
        except ValidationError as exc:
            messages.error(self.request, exc.message)
        return redirect('group_detail_by_id', group_id=group.id)

    def form_invalid(self, form):
        group = self.get_managed_group()
        for errors in form.errors.values():
            for error in errors:
                messages.error(self.request, error)
        return redirect('group_detail_by_id', group_id=group.id)


class WorkGroupRemoveMemberView(GroupManagementMixin, View):
    def post(self, request, user_id: int, *args, **kwargs):
        group = self.get_managed_group()
        viewer_profile = self.get_user_profile()
        target_user = get_object_or_404(User.objects.select_related('profile'), pk=user_id)

        if (
            not self.is_group_admin(group, viewer_profile)
            and hasattr(target_user, 'profile')
            and target_user.profile.role == Profile.Role.MANAGER
        ):
            raise PermissionDenied('Only an administrator can remove a group manager.')

        try:
            group.remove_member(target_user)
            messages.success(request, f'{target_user.username} removed from {group.name}.')
        except ValidationError as exc:
            messages.error(request, exc.message)
        return redirect('group_detail_by_id', group_id=group.id)


class WorkGroupLeaveView(UserProfileMixin, View):
    def post(self, request, *args, **kwargs):
        profile = self.get_user_profile()
        if profile.group is None:
            raise PermissionDenied('You do not belong to any group.')
        group = profile.group
        group.remove_member(request.user)
        messages.success(request, f'You have left {group.name}.')
        return redirect('home')