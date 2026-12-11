import json
from collections import defaultdict
from datetime import date, timedelta
from io import BytesIO

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.static import serve

from . import report, roles
from .forms import CleaningForm, FilterForm, MeterReadingForm, check_photo
from .models import CleaningPhoto, CleaningRecord, Meter, MeterReading, Site, Status

enter_required = user_passes_test(roles.can_enter)
approve_required = user_passes_test(roles.can_approve)
admin_required = user_passes_test(roles.is_admin)


@login_required
def protected_media(request, path):
    """Photos are only visible to logged-in users."""
    return serve(request, path, document_root=settings.MEDIA_ROOT)


# ---------------------------------------------------------------- helpers

def add_units(readings):
    """
    `readings` must be ordered by meter then date. Sets on each reading:
    prev (previous reading object or None), diff (reading - previous), units (kWh = diff x MF)
    and days (gap in days).
    Rejected readings are skipped: they get no units and are never someone's "previous".
    """
    last = {}
    for r in readings:
        if r.status == Status.REJECTED:
            r.prev = r.diff = r.units = r.days = None
            continue
        p = last.get(r.meter_id)
        r.prev = p
        r.diff = (r.reading - p.reading) if p else None
        r.units = r.diff * r.multiplying_factor if p else None
        r.days = (r.date - p.date).days if p else None
        last[r.meter_id] = r
    return readings


def submit_status(obj, user):
    """New entries wait for approval, unless an Approver / Admin made them."""
    if roles.can_approve(user):
        obj.set_review(user, approved=True, remarks="Entered by an approver")
    else:
        obj.set_pending()


def _filter_values(request):
    form = FilterForm(request.GET or None)
    return form, (form.cleaned_data if form.is_valid() else {})


def apply_filter(request, qs):
    """Cleaning records matching the filter form."""
    form, d = _filter_values(request)
    if d.get("site"):
        qs = qs.filter(site=d["site"])
    if d.get("date_from"):
        qs = qs.filter(date__gte=d["date_from"])
    if d.get("date_to"):
        qs = qs.filter(date__lte=d["date_to"])
    if d.get("status"):
        qs = qs.filter(status=d["status"])
    if d.get("mine"):
        qs = qs.filter(uploaded_by=request.user)
    return form, qs


def filtered_readings(request):
    """Readings matching the filter, newest first, each with .units vs. its previous reading."""
    form, d = _filter_values(request)
    qs = MeterReading.objects.select_related("meter__site", "entered_by", "reviewed_by")
    if d.get("site"):
        qs = qs.filter(meter__site=d["site"])
    if d.get("date_to"):
        qs = qs.filter(date__lte=d["date_to"])
    rows = add_units(list(qs.order_by("meter_id", "date")))  # previous readings needed for units
    if d.get("date_from"):
        rows = [r for r in rows if r.date >= d["date_from"]]
    if d.get("status"):
        rows = [r for r in rows if r.status == d["status"]]
    if d.get("mine"):
        rows = [r for r in rows if r.entered_by_id == request.user.pk]
    rows.sort(key=lambda r: (r.meter.site.display_order, r.meter.site.name,
                             r.meter.display_order, r.meter.name))
    rows.sort(key=lambda r: r.date, reverse=True)  # stable: newest date first, meters in order
    return form, rows


def _review_cells(obj):
    who = obj.reviewed_by.get_username() if obj.reviewed_by else ""
    when = timezone.localtime(obj.reviewed_at).strftime("%d-%m-%Y %H:%M") if obj.reviewed_at else ""
    return [obj.get_status_display(), who, when, obj.review_remarks]


def excel_response(filename, title, headers, rows):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="FFE5EAFB")
    for row in rows:
        ws.append(row)
    for col in ws.columns:
        width = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 10), 50)
    ws.freeze_panes = "A2"
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(),
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


def _back(request, default):
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect(default)


def collect_photos(request, keep_count=0):
    """New before/after photos from the request, plus any problems with them."""
    before = request.FILES.getlist("before_photos")
    after = request.FILES.getlist("after_photos")
    errors = []
    if keep_count + len(before) + len(after) == 0:
        errors.append("Please add at least one photo.")
    if keep_count + len(before) + len(after) > settings.MAX_PHOTOS_PER_CLEANING:
        errors.append(f"At most {settings.MAX_PHOTOS_PER_CLEANING} photos per cleaning.")
    errors += [e for e in (check_photo(f) for f in before + after) if e]
    return before, after, errors


def save_photos(rec, before, after):
    for kind, files in ((CleaningPhoto.BEFORE, before), (CleaningPhoto.AFTER, after)):
        for f in files:
            CleaningPhoto.objects.create(record=rec, kind=kind, image=f)


def _sent_message(request, obj, what):
    if obj.is_approved:
        messages.success(request, f"{what} saved and approved.")
    else:
        messages.success(request, f"{what} saved and sent for approval.")


# ---------------------------------------------------------------- dashboard

@login_required
def dashboard(request):
    today = timezone.localdate()
    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    sites = list(Site.objects.filter(is_active=True).prefetch_related("meters"))

    readings = add_units(list(
        MeterReading.objects.filter(date__gte=today - timedelta(days=90), date__lte=today)
        .select_related("meter").order_by("meter_id", "date")))
    gen = defaultdict(lambda: defaultdict(lambda: 0))  # site_id -> date -> units (approved only)
    has_units = defaultdict(set)
    read_today = {r.meter_id for r in readings if r.date == today and not r.is_rejected}
    for r in readings:
        if r.is_approved and r.units is not None and r.date >= days[0]:
            gen[r.meter.site_id][r.date] += r.units
            has_units[r.meter.site_id].add(r.date)

    last_clean = {}
    for c in CleaningRecord.objects.filter(site__in=sites, status=Status.APPROVED).order_by("site_id", "-date"):
        last_clean.setdefault(c.site_id, c)

    rows = []
    for s in sites:
        meters = [m for m in s.meters.all() if m.is_active]
        lc = last_clean.get(s.id)
        rows.append({
            "site": s,
            "meters_total": len(meters),
            "meters_read": sum(1 for m in meters if m.id in read_today),
            "last_clean": lc,
            "days_since_clean": (today - lc.date).days if lc else None,
            "gen": [gen[s.id][d] if d in has_units[s.id] else None for d in days],
            "gen_total": sum(gen[s.id].values()),
        })

    recent = (CleaningRecord.objects.exclude(status=Status.REJECTED).select_related("site", "uploaded_by")
              .prefetch_related("photos")[:6])
    my_rejected = (MeterReading.objects.filter(entered_by=request.user, status=Status.REJECTED).count()
                   + CleaningRecord.objects.filter(uploaded_by=request.user, status=Status.REJECTED).count())
    my_pending = (MeterReading.objects.filter(entered_by=request.user, status=Status.PENDING).count()
                  + CleaningRecord.objects.filter(uploaded_by=request.user, status=Status.PENDING).count())
    return render(request, "solar/dashboard.html", {
        "today": today, "days": days, "rows": rows, "recent": recent,
        "my_rejected": my_rejected, "my_pending": my_pending,
        "readings_done": sum(r["meters_read"] for r in rows),
        "readings_total": sum(r["meters_total"] for r in rows),
        "units_7": sum(r["gen_total"] for r in rows),
        "cleaned_7": sum(1 for r in rows if r["days_since_clean"] is not None and r["days_since_clean"] <= 7),
        "overdue": sum(1 for r in rows if r["days_since_clean"] is None or r["days_since_clean"] > 15),
    })


# ---------------------------------------------------------------- approvals

@login_required
@approve_required
def approvals(request):
    tab = "cleaning" if request.GET.get("tab") == "cleaning" else "readings"
    pending_ids = set(MeterReading.objects.filter(status=Status.PENDING).values_list("id", flat=True))
    readings = []
    if pending_ids:
        meter_ids = MeterReading.objects.filter(id__in=pending_ids).values_list("meter_id", flat=True)
        chain = add_units(list(MeterReading.objects.filter(meter_id__in=set(meter_ids))
                               .select_related("meter__site", "entered_by").order_by("meter_id", "date")))
        readings = sorted((r for r in chain if r.id in pending_ids), key=lambda r: (r.date, r.meter_id))
        for r in readings:
            r.gap = report.inverter_gap(r)
    cleanings = (CleaningRecord.objects.filter(status=Status.PENDING).select_related("site", "uploaded_by")
                 .prefetch_related("photos").order_by("date", "created_at"))
    return render(request, "solar/approvals.html", {
        "tab": tab, "readings": readings, "cleanings": cleanings,
    })


MODELS = {"reading": MeterReading, "cleaning": CleaningRecord}


@login_required
@approve_required
@require_POST
def review(request, kind, pk, decision):
    model = MODELS.get(kind)
    if model is None or decision not in ("approve", "reject"):
        return redirect("approvals")
    obj = get_object_or_404(model, pk=pk)
    remarks = request.POST.get("remarks", "").strip()
    if not obj.is_pending:
        messages.error(request, f"This entry was already {obj.get_status_display().lower()}.")
    elif decision == "reject" and not remarks:
        messages.error(request, "Please write the reason for rejecting, so the person knows what to correct.")
    else:
        obj.set_review(request.user, approved=decision == "approve", remarks=remarks)
        obj.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_remarks"])
        messages.success(request, f"{obj} {'approved' if decision == 'approve' else 'rejected'}.")
    return _back(request, "approvals")


@login_required
@approve_required
@require_POST
def review_bulk(request, kind):
    model = MODELS.get(kind)
    ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
    if model is None or not ids:
        messages.error(request, "Tick at least one entry first.")
        return _back(request, "approvals")
    count = 0
    for obj in model.objects.filter(pk__in=ids, status=Status.PENDING):
        obj.set_review(request.user, approved=True)
        obj.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_remarks"])
        count += 1
    messages.success(request, f"{count} entr{'y' if count == 1 else 'ies'} approved.")
    return _back(request, "approvals")


# ---------------------------------------------------------------- cleaning

@login_required
def cleaning_list(request):
    qs = CleaningRecord.objects.select_related("site", "uploaded_by").prefetch_related("photos")
    form, qs = apply_filter(request, qs)
    page = Paginator(qs, 20).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "solar/cleaning_list.html", {
        "form": form, "page": page, "params": params.urlencode()})


@login_required
@enter_required
def cleaning_new(request):
    errors = []
    if request.method == "POST":
        form = CleaningForm(request.POST)
        before, after, errors = collect_photos(request)
        if form.is_valid() and not errors:
            with transaction.atomic():
                rec = form.save(commit=False)
                rec.uploaded_by = request.user
                submit_status(rec, request.user)
                rec.save()
                save_photos(rec, before, after)
            _sent_message(request, rec, f"Cleaning of {rec.site} with {len(before) + len(after)} photo(s)")
            return redirect("cleaning_detail", pk=rec.pk)
    else:
        form = CleaningForm(initial={"date": timezone.localdate(), "site": request.GET.get("site")})
    return render(request, "solar/cleaning_form.html", {"form": form, "photo_errors": errors})


@login_required
@enter_required
def cleaning_resubmit(request, pk):
    """The uploader corrects a rejected cleaning (details, add / remove photos) and sends it again."""
    rec = get_object_or_404(CleaningRecord, pk=pk, uploaded_by=request.user, status=Status.REJECTED)
    existing = list(rec.photos.all())
    errors = []
    if request.method == "POST":
        form = CleaningForm(request.POST, instance=rec)
        remove = {int(i) for i in request.POST.getlist("remove_photo") if i.isdigit()}
        keep = [p for p in existing if p.id not in remove]
        before, after, errors = collect_photos(request, keep_count=len(keep))
        if form.is_valid() and not errors:
            with transaction.atomic():
                rec = form.save(commit=False)
                submit_status(rec, request.user)
                rec.save()
                for p in existing:
                    if p.id in remove:
                        p.delete()
                save_photos(rec, before, after)
            _sent_message(request, rec, "Corrected cleaning")
            return redirect("cleaning_detail", pk=rec.pk)
    else:
        form = CleaningForm(instance=rec)
    return render(request, "solar/cleaning_form.html", {
        "form": form, "photo_errors": errors, "rec": rec, "existing": existing})


@login_required
def cleaning_detail(request, pk):
    rec = get_object_or_404(CleaningRecord.objects.select_related("site", "uploaded_by", "reviewed_by"), pk=pk)
    photos = list(rec.photos.all())
    return render(request, "solar/cleaning_detail.html", {
        "rec": rec,
        "before": [p for p in photos if p.kind == CleaningPhoto.BEFORE],
        "after": [p for p in photos if p.kind == CleaningPhoto.AFTER],
        "can_resubmit": rec.is_rejected and rec.uploaded_by_id == request.user.pk,
    })


@login_required
@admin_required
@require_POST
def cleaning_delete(request, pk):
    rec = get_object_or_404(CleaningRecord, pk=pk)
    with transaction.atomic():
        for p in rec.photos.all():
            p.delete()
        rec.delete()
    messages.success(request, "Cleaning record and its photos deleted.")
    return redirect("cleaning_list")


@login_required
def cleaning_export(request):
    qs = CleaningRecord.objects.select_related("site", "uploaded_by", "reviewed_by").prefetch_related("photos")
    _, qs = apply_filter(request, qs)
    rows = []
    for c in qs:
        kinds = [p.kind for p in c.photos.all()]
        rows.append([c.date.strftime("%d-%m-%Y"), c.site.name, c.cleaner_name, c.panels_cleaned,
                     kinds.count("before"), kinds.count("after"), c.remarks,
                     c.uploaded_by.get_username() if c.uploaded_by else "",
                     timezone.localtime(c.created_at).strftime("%d-%m-%Y %H:%M"), *_review_cells(c)])
    return excel_response("solar_cleaning.xlsx", "Cleaning",
                          ["Date", "Site", "Cleaned by", "Panels cleaned", "Before photos", "After photos",
                           "Remarks", "Uploaded by", "Uploaded at", "Approval", "Reviewed by", "Reviewed at",
                           "Approver's remarks"], rows)


# ---------------------------------------------------------------- meter readings

def _last_readings_json(editing=None):
    """
    {meter_id: {"mf": "400", "reading": "123.00", "date": "05-12-2026"}} for the live kWh calculation.
    When editing a reading, "previous" means the reading before that one's date.
    """
    out = {m.pk: {"mf": report.num(m.multiplying_factor)} for m in Meter.objects.all()}
    seen = set()
    qs = MeterReading.objects.exclude(status=Status.REJECTED)
    if editing is not None:
        qs = qs.exclude(pk=editing.pk).filter(date__lt=editing.date)
    for r in qs.order_by("meter_id", "-date"):
        if r.meter_id not in seen:
            seen.add(r.meter_id)
            out.setdefault(r.meter_id, {}).update({"reading": str(r.reading), "date": r.date.strftime("%d-%m-%Y")})
    return json.dumps(out)


# ---------------------------------------------------------------- daily generation report (for management)

@login_required
def daily_report(request):
    """The day's generation report per site, in the WhatsApp format management receives."""
    try:
        day = date.fromisoformat(request.GET.get("date", ""))
    except ValueError:
        day = timezone.localdate()
    approved_only = request.GET.get("approved") == "on"
    chain = add_units(list(MeterReading.objects.filter(date__lte=day)
                           .select_related("meter__site", "entered_by", "reviewed_by").order_by("meter_id", "date")))
    todays = [r for r in chain if r.date == day and not r.is_rejected and (r.is_approved or not approved_only)]
    todays.sort(key=lambda r: (r.meter.site.display_order, r.meter.site.name, r.meter.display_order, r.meter.name))
    by_site = defaultdict(list)
    for r in todays:
        by_site[r.meter.site].append(r)
    for r in todays:
        r.gap = report.inverter_gap(r)
    sites = [{"site": site, "readings": rs, "text": report.site_report(site, day, rs),
              "all_approved": all(r.is_approved for r in rs)} for site, rs in by_site.items()]
    read_ids = {r.meter_id for r in todays}
    missing = [m for m in Meter.objects.filter(is_active=True, site__is_active=True).select_related("site")
               if m.pk not in read_ids]
    return render(request, "solar/daily_report.html", {
        "day": day, "sites": sites, "missing": missing, "approved_only": approved_only,
        "all_text": "\n\n".join(s["text"] for s in sites),
        "prev_day": day - timedelta(days=1), "next_day": day + timedelta(days=1),
        "is_today": day >= timezone.localdate(),
    })


@login_required
def reading_list(request):
    form, rows = filtered_readings(request)
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    total = sum(r.units for r in rows if r.units is not None and r.is_approved)
    waiting = sum(1 for r in rows if r.is_pending)
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "solar/reading_list.html", {
        "form": form, "page": page, "total": total, "waiting": waiting, "params": params.urlencode()})


@login_required
@enter_required
def reading_new(request):
    if request.method == "POST":
        form = MeterReadingForm(request.POST, request.FILES)
        if form.is_valid():
            r = form.save(commit=False)
            r.entered_by = request.user
            submit_status(r, request.user)
            r.save()
            _sent_message(request, r, f"Reading {r.reading} for {r.meter} on {r.date:%d-%m-%Y}")
            if "save_next" in request.POST:
                return redirect(f"{request.path}?date={r.date.isoformat()}")
            return redirect("reading_list")
    else:
        form = MeterReadingForm(initial={"date": request.GET.get("date") or timezone.localdate(),
                                         "meter": request.GET.get("meter")})
    return render(request, "solar/reading_form.html", {
        "form": form, "last_json": _last_readings_json(), "is_new": True})


def _save_edited_reading(request, obj, old_photo, resubmit):
    form = MeterReadingForm(request.POST, request.FILES, instance=obj)
    if not form.is_valid():
        return form, None
    r = form.save(commit=False)
    if resubmit:
        submit_status(r, request.user)
    r.save()
    if old_photo and r.photo.name != old_photo:
        r.photo.storage.delete(old_photo)
    return form, r


@login_required
@admin_required
def reading_edit(request, pk):
    obj = get_object_or_404(MeterReading, pk=pk)
    old_photo = obj.photo.name
    form = MeterReadingForm(instance=obj)
    if request.method == "POST":
        form, saved = _save_edited_reading(request, obj, old_photo, resubmit=False)
        if saved:
            messages.success(request, "Reading updated.")
            return redirect("reading_list")
    return render(request, "solar/reading_form.html", {
        "form": form, "obj": obj, "last_json": _last_readings_json(obj), "is_new": False})


@login_required
@enter_required
def reading_resubmit(request, pk):
    """The person who entered a rejected reading corrects it and sends it for approval again."""
    obj = get_object_or_404(MeterReading, pk=pk, entered_by=request.user, status=Status.REJECTED)
    old_photo = obj.photo.name
    form = MeterReadingForm(instance=obj)
    if request.method == "POST":
        form, saved = _save_edited_reading(request, obj, old_photo, resubmit=True)
        if saved:
            _sent_message(request, saved, "Corrected reading")
            return redirect("reading_list")
    return render(request, "solar/reading_form.html", {
        "form": form, "obj": obj, "last_json": _last_readings_json(obj), "is_new": False, "resubmit": True})


@login_required
@admin_required
@require_POST
def reading_delete(request, pk):
    obj = get_object_or_404(MeterReading, pk=pk)
    obj.photo.delete(save=False)
    obj.delete()
    messages.success(request, "Reading deleted.")
    return redirect("reading_list")


@login_required
def reading_export(request):
    _, rows = filtered_readings(request)
    f = lambda v: float(v) if v is not None else None  # noqa: E731
    data = [[r.date.strftime("%d-%m-%Y"), r.meter.site.name, r.meter.name, f(r.reading),
             f(r.prev.reading) if r.prev else None, f(r.diff), f(r.multiplying_factor), f(r.units), r.days,
             f(r.inverter_generation), f(r.plant_availability), f(r.grid_availability),
             "Yes" if r.breakdown else "No", r.breakdown_details, r.remarks,
             r.entered_by.get_username() if r.entered_by else "", *_review_cells(r)] for r in rows]
    return excel_response("solar_meter_readings.xlsx", "Meter Readings",
                          ["Date", "Site", "Meter", "Reading", "Previous reading", "Difference", "MF",
                           "kWh (difference x MF)", "Days since previous", "Inverter generation (kWh)",
                           "Plant availability %", "Grid availability %", "Breakdown", "Breakdown details",
                           "Remarks", "Entered by", "Approval", "Reviewed by", "Reviewed at",
                           "Approver's remarks"], data)


# ---------------------------------------------------------------- logbook: photos and readings together

@login_required
def logbook(request):
    """Each day and site on one card: the meter readings with their photos, and the cleaning photos."""
    if "date_from" not in request.GET and "date_to" not in request.GET:
        get = request.GET.copy()
        get["date_from"] = (timezone.localdate() - timedelta(days=6)).isoformat()
        request.GET = get
    form, readings = filtered_readings(request)
    _, cleanings = apply_filter(request, CleaningRecord.objects.select_related(
        "site", "uploaded_by", "reviewed_by").prefetch_related("photos"))
    days = {}
    for r in readings:
        r.gap = report.inverter_gap(r)
        days.setdefault((r.date, r.meter.site), {"readings": [], "cleanings": []})["readings"].append(r)
    for c in cleanings:
        c.before = [p for p in c.photos.all() if p.kind == CleaningPhoto.BEFORE]
        c.after = [p for p in c.photos.all() if p.kind == CleaningPhoto.AFTER]
        days.setdefault((c.date, c.site), {"readings": [], "cleanings": []})["cleanings"].append(c)
    cards = [{"date": d, "site": s, **v} for (d, s), v in days.items()]
    cards.sort(key=lambda c: (c["site"].display_order, c["site"].name))
    cards.sort(key=lambda c: c["date"], reverse=True)
    page = Paginator(cards, 10).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "solar/logbook.html", {"form": form, "page": page, "params": params.urlencode()})
