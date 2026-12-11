import os
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


def _photo_name(folder, day, filename):
    ext = os.path.splitext(filename)[1].lower() or ".jpg"
    return f"{folder}/{day:%Y/%m}/{day:%Y%m%d}_{uuid.uuid4().hex[:12]}{ext}"


class Profile(models.Model):
    """Extra details for a login (Django's User keeps username, name, email, active and password)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    employee_id = models.CharField("Employee ID", max_length=30, blank=True)
    must_change_password = models.BooleanField(default=False)

    def __str__(self):
        return str(self.user)

    @classmethod
    def of(cls, user):
        profile, _ = cls.objects.get_or_create(user=user)
        return profile


class Site(models.Model):
    """A solar plant / rooftop / block of panels."""

    name = models.CharField(max_length=100, unique=True)
    location = models.CharField(max_length=200, blank=True)
    capacity_kw = models.DecimalField("Capacity (kWp)", max_digits=10, decimal_places=2, null=True, blank=True)
    panel_count = models.PositiveIntegerField("Number of panels", null=True, blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "name"]

    def __str__(self):
        return self.name


class Meter(models.Model):
    """An energy meter (e.g. the ABT meter) whose reading is noted down every day."""

    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name="meters")
    name = models.CharField(max_length=100, help_text='e.g. "ABT meter"')
    unit = models.CharField(max_length=20, default="kWh")
    multiplying_factor = models.DecimalField(
        "Multiplying factor (MF)", max_digits=12, decimal_places=4, default=Decimal("1"),
        validators=[MinValueValidator(Decimal("0.0001"))],
        help_text="kWh = (today's reading - previous reading) x MF. E.g. 400 for an ABT meter with CT/PT ratio 400.")
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["site__display_order", "site__name", "display_order", "name"]
        constraints = [models.UniqueConstraint(fields=["site", "name"], name="unique_meter_name_per_site")]

    def __str__(self):
        return f"{self.site} - {self.name}"


class Status(models.TextChoices):
    PENDING = "pending", "Waiting for approval"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class Approvable(models.Model):
    """
    Every reading and cleaning starts as "Waiting for approval" (unless an Approver/Admin entered it)
    and is approved or rejected by an Approver or Admin. A rejected entry can be corrected and resubmitted.
    """

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_remarks = models.CharField("Approver's remarks", max_length=250, blank=True)

    class Meta:
        abstract = True

    @property
    def is_pending(self):
        return self.status == Status.PENDING

    @property
    def is_approved(self):
        return self.status == Status.APPROVED

    @property
    def is_rejected(self):
        return self.status == Status.REJECTED

    def set_review(self, user, approved, remarks=""):
        """Record an approval / rejection (the caller saves)."""
        self.status = Status.APPROVED if approved else Status.REJECTED
        self.reviewed_by = user
        self.reviewed_at = timezone.now()
        self.review_remarks = remarks[:250]

    def set_pending(self):
        self.status = Status.PENDING
        self.reviewed_by = None
        self.reviewed_at = None


class CleaningRecord(Approvable):
    """One cleaning of a site, with its before / after photos."""

    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name="cleanings")
    date = models.DateField(db_index=True)
    cleaner_name = models.CharField("Cleaned by (name)", max_length=100, blank=True,
                                    help_text="Person / contractor who cleaned, if different from you.")
    panels_cleaned = models.PositiveIntegerField("Panels cleaned", null=True, blank=True)
    remarks = models.TextField(blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-created_at"]

    def __str__(self):
        return f"{self.site} cleaning @ {self.date:%d-%m-%Y}"


def cleaning_photo_path(instance, filename):
    return _photo_name("cleaning", instance.record.date, filename)


class CleaningPhoto(models.Model):
    BEFORE = "before"
    AFTER = "after"
    KIND_CHOICES = [(BEFORE, "Before cleaning"), (AFTER, "After cleaning")]

    record = models.ForeignKey(CleaningRecord, on_delete=models.CASCADE, related_name="photos")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    image = models.FileField(upload_to=cleaning_photo_path)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["kind", "id"]

    def delete(self, *args, **kwargs):
        self.image.delete(save=False)
        super().delete(*args, **kwargs)


def meter_photo_path(instance, filename):
    return _photo_name("meter", instance.date, filename)


class MeterReading(Approvable):
    """The reading shown on a meter on a date, with a photo of the meter display as proof."""

    meter = models.ForeignKey(Meter, on_delete=models.PROTECT, related_name="readings")
    date = models.DateField(db_index=True)
    reading = models.DecimalField("Meter reading", max_digits=14, decimal_places=2)
    multiplying_factor = models.DecimalField(
        "MF", max_digits=12, decimal_places=4, default=Decimal("1"),
        help_text="The meter's multiplying factor when this reading was saved.")
    photo = models.FileField("Photo of meter", upload_to=meter_photo_path)
    inverter_generation = models.DecimalField(
        "Inverter generation (kWh)", max_digits=14, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)], help_text="Total kWh shown by the inverters for the day.")
    plant_availability = models.DecimalField(
        "Plant availability (%)", max_digits=5, decimal_places=2, default=Decimal("100"),
        validators=[MinValueValidator(0), MaxValueValidator(100)])
    grid_availability = models.DecimalField(
        "Grid availability (%)", max_digits=5, decimal_places=2, default=Decimal("100"),
        validators=[MinValueValidator(0), MaxValueValidator(100)])
    breakdown = models.BooleanField("Breakdown", default=False)
    breakdown_details = models.CharField("Breakdown details", max_length=300, blank=True)
    remarks = models.TextField(blank=True, help_text="Work done today, e.g. all strings checked, inverter fan cleaning.")
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "meter__site__display_order", "meter__display_order"]
        constraints = [models.UniqueConstraint(fields=["meter", "date"], name="one_reading_per_meter_per_day")]

    def __str__(self):
        return f"{self.meter} @ {self.date:%d-%m-%Y}: {self.reading}"
