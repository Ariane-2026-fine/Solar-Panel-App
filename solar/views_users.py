"""User management pages, laid out like the NPD Request System's Users pages."""
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.debug import sensitive_post_parameters

from . import roles
from .forms import AdminSetPasswordForm, UserForm, UserSearchForm
from .models import Profile

admin_required = user_passes_test(roles.is_admin)


def _active_admins(exclude=None):
    qs = User.objects.filter(is_superuser=True, is_active=True)
    return qs.exclude(pk=exclude.pk) if exclude else qs


def _guard_last_admin(request, user, new_role, new_active):
    """Stop an Admin removing the last active Admin, or deactivating themselves."""
    losing_admin = user.is_superuser and user.is_active and (new_role != roles.ADMIN or not new_active)
    if losing_admin and not _active_admins(exclude=user).exists():
        messages.error(request, "There must always be at least one active Admin.")
        return False
    if user.pk == request.user.pk and not new_active:
        messages.error(request, "You can't deactivate your own account.")
        return False
    return True


def _save_user(form):
    user = form.save()
    roles.set_role(user, form.cleaned_data["role"])
    profile = Profile.of(user)
    profile.employee_id = form.cleaned_data["employee_id"].strip()
    profile.save(update_fields=["employee_id"])
    return user


@login_required
@admin_required
def user_list(request):
    form = UserSearchForm(request.GET or None)
    users = User.objects.select_related("profile").prefetch_related("groups").order_by("-is_active", "first_name",
                                                                                         "username")
    if form.is_valid():
        q = form.cleaned_data["q"].strip()
        if q:
            users = users.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q)
                                 | Q(email__icontains=q) | Q(profile__employee_id__icontains=q))
        role = form.cleaned_data["role"]
        if role == roles.ADMIN:
            users = users.filter(is_superuser=True)
        elif role in roles.GROUP_OF:
            users = users.filter(is_superuser=False, groups__name=roles.GROUP_OF[role])
        elif role == roles.OPERATOR:
            users = users.filter(is_superuser=False).exclude(groups__name__in=roles.GROUP_OF.values())
        status = form.cleaned_data["status"]
        if status:
            users = users.filter(is_active=status == "active")
    page = Paginator(users.distinct(), 30).get_page(request.GET.get("page"))
    for u in page.object_list:
        u.role_label = roles.role_label(roles.get_role(u))
        u.employee_id = getattr(getattr(u, "profile", None), "employee_id", "")
    return render(request, "solar/users/list.html", {"form": form, "page": page})


@login_required
@admin_required
def user_add(request):
    form = UserForm(request.POST or None, initial={"role": roles.OPERATOR, "is_active": True})
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save(commit=False)
            user.set_unusable_password()
            user.save()
            form.instance = user
            user = _save_user(form)
        if request.POST.get("password_method", "set") == "set":
            messages.success(request, f"{user.username} added. Now choose their password.")
            return redirect("user_set_password", pk=user.pk)
        messages.success(request, f"{user.username} added. They can't sign in until you set a password.")
        return redirect("user_edit", pk=user.pk)
    return render(request, "solar/users/form.html", {"form": form, "adding": True})


@login_required
@admin_required
def user_edit(request, pk):
    subject = get_object_or_404(User, pk=pk)
    form = UserForm(request.POST or None, instance=subject)
    if request.method == "POST" and form.is_valid():
        before = User.objects.get(pk=pk)
        if _guard_last_admin(request, before, form.cleaned_data["role"], form.cleaned_data["is_active"]):
            with transaction.atomic():
                _save_user(form)
            messages.success(request, "User saved.")
            return redirect("user_edit", pk=pk)
        subject.refresh_from_db()
    return render(request, "solar/users/form.html", {
        "form": form, "adding": False, "subject": subject,
        "subject_role": roles.role_label(roles.get_role(subject)),
        "must_change": Profile.of(subject).must_change_password,
    })


@login_required
@admin_required
@sensitive_post_parameters("new_password1", "new_password2")
def user_set_password(request, pk):
    subject = get_object_or_404(User, pk=pk)
    form = AdminSetPasswordForm(subject, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        profile = Profile.of(user)
        profile.must_change_password = form.cleaned_data["must_change"] and user.pk != request.user.pk
        profile.save(update_fields=["must_change_password"])
        if user.pk == request.user.pk:
            update_session_auth_hash(request, user)
        msg = f"Password set for {user.username}. Tell it to them in person or by phone."
        if profile.must_change_password:
            msg += " They will be asked to choose their own password when they sign in."
        if not user.is_active:
            msg += " The account is inactive, so they can't sign in until you activate it."
        messages.success(request, msg)
        return redirect("user_edit", pk=user.pk)
    return render(request, "solar/users/set_password.html", {"form": form, "subject": subject})


@login_required
@sensitive_post_parameters()
def change_password(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    form.fields["old_password"].label = "Current password"
    form.fields["new_password1"].help_text = "At least 8 characters. Not only numbers, not a common word."
    form.fields["new_password2"].label = "Type it again"
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        Profile.objects.filter(user=user).update(must_change_password=False)
        messages.success(request, "Your password has been changed.")
        return redirect("dashboard")
    return render(request, "solar/users/change_password.html", {"form": form})
