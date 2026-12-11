from django.urls import reverse

from . import roles
from .models import CleaningRecord, MeterReading, Status

# (label, url name, icon, who sees it, url names that light it up)
NAV = [
    ("Dashboard", "dashboard", "home", "all", ["dashboard"]),
    ("Photos & Readings", "logbook", "book", "all", ["logbook"]),
    ("Daily Report", "daily_report", "report", "all", ["daily_report"]),
    ("Approvals", "approvals", "check", "approve", ["approvals"]),
    ("Upload Cleaning", "cleaning_new", "camera", "enter", ["cleaning_new"]),
    ("Cleaning History", "cleaning_list", "images", "all", ["cleaning_list", "cleaning_detail", "cleaning_resubmit"]),
    ("Enter Reading", "reading_new", "bolt", "enter", ["reading_new"]),
    ("Meter Readings", "reading_list", "list", "all", ["reading_list", "reading_edit", "reading_resubmit"]),
    ("Users", "user_list", "users", "admin", ["user_list", "user_add", "user_edit", "user_set_password"]),
    ("Sites & Meters", "admin:index", "gear", "admin", []),
]


def pending_count():
    return (MeterReading.objects.filter(status=Status.PENDING).count()
            + CleaningRecord.objects.filter(status=Status.PENDING).count())


def nav(request):
    user = request.user
    if not user.is_authenticated:
        return {}
    role = roles.get_role(user)
    allowed = {
        "all": True,
        "enter": role in (roles.ADMIN, roles.APPROVER, roles.OPERATOR),
        "approve": role in (roles.ADMIN, roles.APPROVER),
        "admin": role == roles.ADMIN,
    }
    waiting = pending_count() if allowed["approve"] else 0
    current = getattr(request.resolver_match, "url_name", "")
    items = [
        {"label": label, "url": reverse(name), "icon": icon, "active": current in active,
         "count": waiting if name == "approvals" else 0}
        for label, name, icon, who, active in NAV if allowed[who]
    ]
    return {
        "role": role,
        "role_label": roles.role_label(role),
        "can_enter": allowed["enter"],
        "can_approve": allowed["approve"],
        "is_admin": allowed["admin"],
        "nav_items": items,
        "approvals_waiting": waiting,
    }
