import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import CleaningRecord, Meter, MeterReading, Site
from .roles import VIEWER_GROUP

TMP_MEDIA = tempfile.mkdtemp()


def jpg(name="p.jpg"):
    return SimpleUploadedFile(name, b"\xff\xd8\xff\xe0fakejpeg", content_type="image/jpeg")


@override_settings(MEDIA_ROOT=TMP_MEDIA)
class SolarTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.site = Site.objects.create(name="Roof A", panel_count=100)
        self.meter = Meter.objects.create(site=self.site, name="Meter 1")
        self.op = User.objects.create_user("op", password="x")
        self.admin = User.objects.create_superuser("boss", password="x")
        self.viewer = User.objects.create_user("view", password="x")
        self.viewer.groups.add(Group.objects.create(name=VIEWER_GROUP))
        self.today = timezone.localdate()

    def add_reading(self, day, value):
        return self.client.post(reverse("reading_new"), {
            "meter": self.meter.pk, "date": day.isoformat(), "reading": value, "photo": jpg()})

    def test_login_required(self):
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)

    def test_cleaning_upload(self):
        self.client.force_login(self.op)
        r = self.client.post(reverse("cleaning_new"), {
            "site": self.site.pk, "date": self.today.isoformat(), "panels_cleaned": 50,
            "before_photos": [jpg("b1.jpg"), jpg("b2.jpg")], "after_photos": [jpg("a1.jpg")]})
        rec = CleaningRecord.objects.get()
        self.assertRedirects(r, reverse("cleaning_detail", args=[rec.pk]))
        self.assertEqual(rec.photos.filter(kind="before").count(), 2)
        self.assertEqual(rec.photos.filter(kind="after").count(), 1)
        page = self.client.get(reverse("cleaning_detail", args=[rec.pk]))
        self.assertContains(page, "Before cleaning (2)")
        photo_url = rec.photos.first().image.url
        self.assertEqual(self.client.get(photo_url).status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(photo_url).status_code, 302)  # photos need login

    def test_cleaning_needs_photo_and_rejects_non_images(self):
        self.client.force_login(self.op)
        r = self.client.post(reverse("cleaning_new"), {"site": self.site.pk, "date": self.today.isoformat()})
        self.assertContains(r, "at least one photo")
        bad = SimpleUploadedFile("virus.exe", b"MZ")
        r = self.client.post(reverse("cleaning_new"), {
            "site": self.site.pk, "date": self.today.isoformat(), "after_photos": [bad]})
        self.assertContains(r, "is not a photo")
        self.assertFalse(CleaningRecord.objects.exists())

    def test_readings_and_units(self):
        self.client.force_login(self.op)
        d1, d2 = self.today - timedelta(days=2), self.today
        self.add_reading(d1, "1000.50")
        self.add_reading(d2, "1120.75")
        self.assertEqual(MeterReading.objects.count(), 2)
        self.assertTrue(all(r.is_pending for r in MeterReading.objects.all()))
        page = self.client.get(reverse("reading_list"))
        self.assertContains(page, "120.25")
        self.assertContains(page, "Waiting for approval")
        dash = self.client.get(reverse("dashboard"))
        self.assertContains(dash, "1 / 1 done")
        self.assertNotContains(dash, "120.25")  # not approved yet, so not counted
        MeterReading.objects.update(status="approved")
        self.assertContains(self.client.get(reverse("dashboard")), "120.25")

    def test_operator_entries_wait_for_approval_admin_entries_do_not(self):
        self.client.force_login(self.op)
        self.add_reading(self.today - timedelta(days=1), "100")
        self.assertEqual(MeterReading.objects.get().status, "pending")
        self.client.force_login(self.admin)
        self.add_reading(self.today, "150")
        r = MeterReading.objects.get(date=self.today)
        self.assertEqual((r.status, r.reviewed_by), ("approved", self.admin))

    def test_approve_and_reject_reading(self):
        self.client.force_login(self.op)
        self.add_reading(self.today - timedelta(days=1), "100")
        self.add_reading(self.today, "150")
        r1, r2 = MeterReading.objects.order_by("date")
        # Operators can't approve.
        self.client.post(reverse("review", args=["reading", r1.pk, "approve"]))
        r1.refresh_from_db()
        self.assertTrue(r1.is_pending)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("approvals"))
        self.assertContains(page, "Meter readings <span class=\"n\">2</span>", html=False)
        # Reject needs a reason.
        self.client.post(reverse("review", args=["reading", r2.pk, "reject"]), {"remarks": ""})
        r2.refresh_from_db()
        self.assertTrue(r2.is_pending)
        self.client.post(reverse("review", args=["reading", r2.pk, "reject"]), {"remarks": "Photo is blurred"})
        self.client.post(reverse("review_bulk", args=["reading"]), {"ids": [r1.pk]})
        r1.refresh_from_db(); r2.refresh_from_db()
        self.assertEqual((r1.status, r2.status, r2.review_remarks), ("approved", "rejected", "Photo is blurred"))
        # Operator sees the reason, and can't enter a new one for that date - they correct and resubmit.
        self.client.force_login(self.op)
        self.assertContains(self.client.get(reverse("dashboard")), "1 of your entry was rejected")
        self.assertContains(self.client.get(reverse("reading_list")), "Photo is blurred")
        resp = self.add_reading(self.today, "160")
        self.assertContains(resp, "was rejected")
        resp = self.client.post(reverse("reading_resubmit", args=[r2.pk]), {
            "meter": self.meter.pk, "date": self.today.isoformat(), "reading": "160", "photo": jpg()})
        self.assertRedirects(resp, reverse("reading_list"))
        r2.refresh_from_db()
        self.assertEqual((r2.status, r2.reading), ("pending", Decimal("160")))
        # Someone else can't resubmit it.
        r2.status = "rejected"; r2.save()
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("reading_resubmit", args=[r2.pk])).status_code, 302)

    def test_approve_reject_and_resubmit_cleaning(self):
        self.client.force_login(self.op)
        self.client.post(reverse("cleaning_new"), {
            "site": self.site.pk, "date": self.today.isoformat(),
            "before_photos": [jpg("b1.jpg")], "after_photos": [jpg("a1.jpg")]})
        rec = CleaningRecord.objects.get()
        self.assertTrue(rec.is_pending)
        self.assertContains(self.client.get(reverse("dashboard")), "never")  # pending doesn't count as cleaned
        approver = User.objects.create_user("sup", password="x")
        from .roles import APPROVER, set_role
        set_role(approver, APPROVER)
        self.client.force_login(approver)
        self.assertEqual(self.client.get(reverse("user_list")).status_code, 302)  # approvers don't manage users
        self.client.post(reverse("review", args=["cleaning", rec.pk, "reject"]), {"remarks": "After photo is dark"})
        rec.refresh_from_db()
        self.assertTrue(rec.is_rejected)
        self.client.force_login(self.op)
        after_photo = rec.photos.get(kind="after")
        resp = self.client.post(reverse("cleaning_resubmit", args=[rec.pk]), {
            "site": self.site.pk, "date": self.today.isoformat(), "remove_photo": [after_photo.pk],
            "after_photos": [jpg("a2.jpg")]})
        self.assertRedirects(resp, reverse("cleaning_detail", args=[rec.pk]))
        rec.refresh_from_db()
        self.assertTrue(rec.is_pending)
        self.assertEqual(rec.photos.count(), 2)
        self.assertFalse(rec.photos.filter(pk=after_photo.pk).exists())
        self.client.force_login(approver)
        self.client.post(reverse("review", args=["cleaning", rec.pk, "approve"]))
        rec.refresh_from_db()
        self.assertTrue(rec.is_approved)
        self.assertContains(self.client.get(reverse("dashboard")), "today")

    def test_reading_checks(self):
        self.client.force_login(self.op)
        self.add_reading(self.today - timedelta(days=1), "500")
        r = self.add_reading(self.today, "400")
        self.assertContains(r, "cannot be lower")
        r = self.add_reading(self.today - timedelta(days=1), "600")
        self.assertContains(r, "already saved")
        r = self.add_reading(self.today + timedelta(days=1), "600")
        self.assertContains(r, "future")
        r = self.client.post(reverse("reading_new"), {
            "meter": self.meter.pk, "date": self.today.isoformat(), "reading": "600"})
        self.assertContains(r, "This field is required")
        self.assertEqual(MeterReading.objects.count(), 1)

    def test_roles(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("reading_new")).status_code, 302)
        self.assertEqual(self.client.get(reverse("cleaning_new")).status_code, 302)
        self.assertEqual(self.client.get(reverse("reading_list")).status_code, 200)
        self.client.force_login(self.op)
        self.add_reading(self.today, "10")
        rd = MeterReading.objects.get()
        self.assertEqual(self.client.get(reverse("reading_edit", args=[rd.pk])).status_code, 302)
        self.client.force_login(self.admin)
        r = self.client.post(reverse("reading_edit", args=[rd.pk]), {
            "meter": self.meter.pk, "date": self.today.isoformat(), "reading": "12"})
        self.assertRedirects(r, reverse("reading_list"))
        rd.refresh_from_db()
        self.assertEqual(rd.reading, Decimal("12"))
        self.assertTrue(rd.photo)  # kept old photo

    def test_user_pages_admin_only(self):
        self.client.force_login(self.op)
        self.assertEqual(self.client.get(reverse("user_list")).status_code, 302)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("user_list"), {"role": "viewer"})
        self.assertContains(page, "<td>view</td>", html=False)
        self.assertNotContains(page, "<td>boss</td>", html=False)
        self.assertNotContains(page, "<td>op</td>", html=False)

    def test_add_user_set_password_and_forced_change(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("user_add"), {
            "first_name": "Ramesh Kumar", "username": "ramesh", "email": "", "employee_id": "E101",
            "role": "viewer", "is_active": "on", "password_method": "set"})
        u = User.objects.get(username="ramesh")
        self.assertRedirects(r, reverse("user_set_password", args=[u.pk]))
        self.assertFalse(u.has_usable_password())
        self.assertTrue(u.groups.filter(name=VIEWER_GROUP).exists())
        self.assertEqual(u.profile.employee_id, "E101")
        r = self.client.post(reverse("user_set_password", args=[u.pk]), {
            "new_password1": "SunPanel#2026", "new_password2": "SunPanel#2026", "must_change": "on"})
        self.assertRedirects(r, reverse("user_edit", args=[u.pk]))
        # The new user must choose their own password before anything else.
        self.client.logout()
        self.assertTrue(self.client.login(username="ramesh", password="SunPanel#2026"))
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("change_password"))
        r = self.client.post(reverse("change_password"), {
            "old_password": "SunPanel#2026", "new_password1": "MyOwn#Pass99", "new_password2": "MyOwn#Pass99"})
        self.assertRedirects(r, reverse("dashboard"))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_last_admin_and_duplicate_username(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("user_edit", args=[self.admin.pk]), {
            "first_name": "Boss", "username": "boss", "role": "operator", "is_active": "on"}, follow=True)
        self.assertContains(r, "at least one active Admin")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_superuser)
        r = self.client.post(reverse("user_add"), {"first_name": "X", "username": "OP", "role": "operator"})
        self.assertContains(r, "already has this username")

    def test_generation_report_with_multiplying_factor(self):
        """The example message management gets: 11655-11645=10*400 = 4000 kWh, inverter 3994 kWh."""
        self.meter.name = "ABT meter"
        self.meter.multiplying_factor = Decimal("400")
        self.meter.save()
        self.client.force_login(self.admin)
        self.add_reading(self.today - timedelta(days=1), "11645")
        r = self.client.post(reverse("reading_new"), {
            "meter": self.meter.pk, "date": self.today.isoformat(), "reading": "11655", "photo": jpg(),
            "inverter_generation": "3994", "plant_availability": "100", "grid_availability": "100",
            "breakdown": "no", "remarks": "All string check\nAll inverter fan cleaning work"})
        self.assertRedirects(r, reverse("reading_list"))
        saved = MeterReading.objects.get(date=self.today)
        self.assertEqual(saved.multiplying_factor, Decimal("400"))
        page = self.client.get(reverse("daily_report"), {"date": self.today.isoformat()})
        text = page.context["sites"][0]["text"]
        for line in ["*ABT meter*", "11655 - 11645 = 10 x 400", "= *4000 kWh*", "3994 kWh",
                     "*Plant availability* :- 100%", "*Grid availability* :- 100%", "*Breakdown* :- No",
                     "*Remarks* :- All string check\nAll inverter fan cleaning work"]:
            self.assertIn(line, text)
        self.assertContains(self.client.get(reverse("dashboard")), "4000")
        # Changing the MF later doesn't change readings already saved.
        self.meter.multiplying_factor = Decimal("1")
        self.meter.save()
        self.assertIn("= *4000 kWh*", self.client.get(reverse("daily_report"),
                                                       {"date": self.today.isoformat()}).context["sites"][0]["text"])

    def test_breakdown_needs_details_and_availability_limits(self):
        self.client.force_login(self.op)
        r = self.client.post(reverse("reading_new"), {
            "meter": self.meter.pk, "date": self.today.isoformat(), "reading": "10", "photo": jpg(),
            "plant_availability": "120", "grid_availability": "100", "breakdown": "yes"})
        self.assertContains(r, "Please write what broke down")
        self.assertContains(r, "less than or equal to 100")
        self.assertFalse(MeterReading.objects.exists())

    def test_photos_and_readings_on_one_page(self):
        self.client.force_login(self.op)
        self.add_reading(self.today, "500")
        self.client.post(reverse("cleaning_new"), {
            "site": self.site.pk, "date": self.today.isoformat(), "cleaner_name": "Suresh",
            "before_photos": [jpg("b1.jpg")], "after_photos": [jpg("a1.jpg")]})
        self.client.post(reverse("cleaning_new"), {  # 30 days ago: outside the default last 7 days
            "site": self.site.pk, "date": (self.today - timedelta(days=30)).isoformat(),
            "cleaner_name": "Old cleaner", "before_photos": [jpg()]})
        page = self.client.get(reverse("logbook"))
        self.assertEqual(page.status_code, 200)
        cards = list(page.context["page"])
        self.assertEqual(len(cards), 1)
        self.assertEqual(len(cards[0]["readings"]), 1)
        self.assertEqual(len(cards[0]["cleanings"][0].before), 1)
        self.assertEqual(len(cards[0]["cleanings"][0].after), 1)
        self.assertContains(page, "Suresh")
        self.assertNotContains(page, "Old cleaner")
        older = self.client.get(reverse("logbook"), {"date_from": (self.today - timedelta(days=40)).isoformat()})
        self.assertContains(older, "Old cleaner")

    def test_excel_exports(self):
        self.client.force_login(self.op)
        self.add_reading(self.today, "10")
        for name in ("reading_export", "cleaning_export"):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.content.startswith(b"PK"))
