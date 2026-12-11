"""
Four roles, stored on Django's built-in user fields / groups:

- Admin:    is_superuser - everything: users, sites and meters, approvals, edit and delete records
- Approver: member of the "Approver" group - approves / rejects readings and cleanings, can also enter them
- Operator: any other user - uploads cleaning photos and enters meter readings (they need approval)
- Viewer:   member of the "Viewer" group - can only look and download Excel
"""
from django.contrib.auth.models import Group

ADMIN = "admin"
APPROVER = "approver"
OPERATOR = "operator"
VIEWER = "viewer"
VIEWER_GROUP = "Viewer"
APPROVER_GROUP = "Approver"
GROUP_OF = {VIEWER: VIEWER_GROUP, APPROVER: APPROVER_GROUP}

ROLE_CHOICES = [
    (OPERATOR, "Operator"),
    (APPROVER, "Approver"),
    (VIEWER, "Viewer"),
    (ADMIN, "Admin"),
]
ROLE_HELP = ("Operator: uploads cleaning photos and enters meter readings; these need approval. "
             "Approver: approves or rejects them (and their own entries need no approval). "
             "Viewer: can only look and download Excel. "
             "Admin: everything, including users, sites and meters.")


def get_role(user):
    if not user.is_authenticated:
        return None
    if user.is_superuser:
        return ADMIN
    names = {g.name for g in user.groups.all()}
    if APPROVER_GROUP in names:
        return APPROVER
    if VIEWER_GROUP in names:
        return VIEWER
    return OPERATOR


def role_label(role):
    return dict(ROLE_CHOICES).get(role, "")


def set_role(user, role):
    """Apply a role to an already-saved user."""
    user.is_staff = user.is_superuser = role == ADMIN
    user.save(update_fields=["is_staff", "is_superuser"])
    for r, name in GROUP_OF.items():
        group, _ = Group.objects.get_or_create(name=name)
        if role == r:
            user.groups.add(group)
        else:
            user.groups.remove(group)


def can_enter(user):
    return get_role(user) in (ADMIN, APPROVER, OPERATOR)


def can_approve(user):
    return get_role(user) in (ADMIN, APPROVER)


def is_admin(user):
    return get_role(user) == ADMIN
