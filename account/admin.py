from django.contrib import admin

from .models import Profile, WorkGroup


class GroupProfileInline(admin.TabularInline):
    model = Profile
    extra = 0
    fields = ('user', 'role', 'updated_at')
    readonly_fields = ('user', 'updated_at')
    can_delete = False


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'role', 'group', 'updated_at')
    list_filter = ('role', 'group')
    search_fields = ('user__username', 'user__email', 'group__name')
    readonly_fields = ('created_at', 'updated_at')

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if not request.user.is_superuser:
            readonly.append('role')
        return readonly


@admin.register(WorkGroup)
class WorkGroupAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'owner', 'managers_count', 'members_count', 'created_at')
    search_fields = ('name', 'owner__username')
    readonly_fields = ('created_at', 'updated_at')
    inlines = [GroupProfileInline]

    @admin.display(description='Managers')
    def managers_count(self, obj: WorkGroup) -> int:
        return obj.members.filter(role=Profile.Role.MANAGER).count()

    @admin.display(description='Members')
    def members_count(self, obj: WorkGroup) -> int:
        return obj.members.filter(role=Profile.Role.MEMBER).count()