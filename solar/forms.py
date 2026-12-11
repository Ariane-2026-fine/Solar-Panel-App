import os
from decimal import Decimal

from django import forms
from django.conf import settings
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import User
from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone

from . import roles
from .models import CleaningRecord, Meter, MeterReading, Profile, Site, Status


def check_photo(f):
    """Return an error message for an unacceptable upload, or None."""
    ext = os.path.splitext(f.name)[1].lower()
    if ext not in settings.PHOTO_EXTENSIONS:
        return f'"{f.name}" is not a photo (allowed: {", ".join(settings.PHOTO_EXTENSIONS)}).'
    if f.size > settings.PHOTO_MAX_MB * 1024 * 1024:
        return f'"{f.name}" is larger than {settings.PHOTO_MAX_MB} MB.'
    return None


def _not_future(day):
    if day and day > timezone.localdate():
        raise forms.ValidationError("The date cannot be in the future.")
    return day


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class CleaningForm(forms.ModelForm):
    class Meta:
        model = CleaningRecord
        fields = ["site", "date", "cleaner_name", "panels_cleaned", "remarks"]
        widgets = {"date": DateInput(), "remarks": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["site"].queryset = Site.objects.filter(is_active=True)

    def clean_date(self):
        return _not_future(self.cleaned_data["date"])


class MeterReadingForm(forms.ModelForm):
    class Meta:
        model = MeterReading
        fields = ["meter", "date", "reading", "photo", "inverter_generation", "plant_availability",
                  "grid_availability", "breakdown", "breakdown_details", "remarks"]
        widgets = {
            "date": DateInput(),
            "reading": forms.NumberInput(attrs={"step": "0.01", "min": "0", "inputmode": "decimal"}),
            "inverter_generation": forms.NumberInput(attrs={"step": "0.01", "min": "0", "inputmode": "decimal"}),
            "plant_availability": forms.NumberInput(attrs={"step": "0.01", "min": "0", "max": "100",
                                                           "inputmode": "decimal"}),
            "grid_availability": forms.NumberInput(attrs={"step": "0.01", "min": "0", "max": "100",
                                                          "inputmode": "decimal"}),
            "breakdown_details": forms.TextInput(attrs={"placeholder": "What broke down, and for how long"}),
            "remarks": forms.Textarea(attrs={"rows": 3, "placeholder": "e.g. All strings checked. All inverter fan cleaning work."}),
            "photo": forms.ClearableFileInput(attrs={"accept": "image/*", "capture": "environment",
                                                     "data-compress": "1"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        qs = Meter.objects.filter(is_active=True, site__is_active=True).select_related("site")
        if self.instance.pk:  # keep the current meter selectable even if it was deactivated since
            qs = qs | Meter.objects.filter(pk=self.instance.meter_id)
        self.fields["meter"].queryset = qs
        if self.instance.pk:
            self.fields["photo"].required = False
            self.fields["photo"].help_text = "Leave empty to keep the current photo."
        self.initial["breakdown"] = "yes" if self.instance.breakdown else "no"
        for name in ("plant_availability", "grid_availability"):
            self.fields[name].required = False
            self.fields[name].help_text = "Leave as 100 if there was no outage."

    breakdown = forms.TypedChoiceField(label="Breakdown", choices=[("no", "No"), ("yes", "Yes")], required=False,
                                       coerce=lambda v: v == "yes", empty_value=False,
                                       widget=forms.RadioSelect, initial="no")

    def clean_plant_availability(self):
        value = self.cleaned_data.get("plant_availability")
        return Decimal("100") if value is None else value

    def clean_grid_availability(self):
        value = self.cleaned_data.get("grid_availability")
        return Decimal("100") if value is None else value

    def save(self, commit=True):
        # Keep the MF the meter had on this day, so changing the MF later doesn't change old figures.
        self.instance.multiplying_factor = self.instance.meter.multiplying_factor
        return super().save(commit)

    def clean_date(self):
        return _not_future(self.cleaned_data["date"])

    def clean_photo(self):
        f = self.cleaned_data.get("photo")
        if isinstance(f, UploadedFile):  # a new upload (not the photo already saved)
            err = check_photo(f)
            if err:
                raise forms.ValidationError(err)
        return f

    def clean(self):
        data = super().clean()
        if data.get("breakdown") and not data.get("breakdown_details", "").strip():
            self.add_error("breakdown_details", "Please write what broke down.")
        if not data.get("breakdown"):
            data["breakdown_details"] = ""
        meter, day, value = data.get("meter"), data.get("date"), data.get("reading")
        if not (meter and day and value is not None):
            return data
        others = MeterReading.objects.filter(meter=meter).exclude(pk=self.instance.pk)
        same_day = others.filter(date=day).first()
        if same_day and same_day.is_rejected:
            raise forms.ValidationError(
                f"The reading for {meter} on {day:%d-%m-%Y} was rejected. Open it from Meter Readings and use "
                f"'Correct & resubmit' instead of entering a new one.")
        if same_day:
            raise forms.ValidationError(
                f"A reading for {meter} on {day:%d-%m-%Y} is already saved. Ask an Admin to correct it.")
        others = others.exclude(status=Status.REJECTED)  # rejected readings are not compared against
        prev = others.filter(date__lt=day).order_by("-date").first()
        nxt = others.filter(date__gt=day).order_by("date").first()
        if prev and value < prev.reading:
            self.add_error("reading", f"Reading cannot be lower than the previous reading "
                                      f"{prev.reading} on {prev.date:%d-%m-%Y}.")
        if nxt and value > nxt.reading:
            self.add_error("reading", f"Reading cannot be higher than the later reading "
                                      f"{nxt.reading} on {nxt.date:%d-%m-%Y}.")
        return data


# ---------------------------------------------------------------- users (same fields as the NPD app)

class UserForm(forms.ModelForm):
    employee_id = forms.CharField(label="Employee ID", max_length=30, required=False)
    role = forms.ChoiceField(label="Role", choices=roles.ROLE_CHOICES, help_text=roles.ROLE_HELP)

    class Meta:
        model = User
        fields = ["first_name", "username", "email", "employee_id", "role", "is_active"]
        labels = {"first_name": "Name", "email": "Email address", "is_active": "Account is active"}
        help_texts = {"username": "Used to sign in. Letters, numbers and . @ + - _ only.",
                      "is_active": "Untick to stop this person signing in. Their records are kept."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        if self.instance.pk:
            self.fields["role"].initial = roles.get_role(self.instance)
            self.fields["employee_id"].initial = Profile.of(self.instance).employee_id

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        clash = User.objects.filter(username__iexact=username).exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError("Another user already has this username.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if email and User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another user already has this email address.")
        return email


class AdminSetPasswordForm(SetPasswordForm):
    """An Admin sets someone's password. Only the hash is stored."""

    must_change = forms.BooleanField(
        label="Ask them to choose their own password the next time they sign in (recommended)",
        required=False, initial=True)

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.fields["new_password1"].label = "New password"
        self.fields["new_password2"].label = "Type it again"
        self.fields["new_password1"].help_text = "At least 8 characters. Not only numbers, not a common word."


class UserSearchForm(forms.Form):
    q = forms.CharField(label="Search", required=False,
                        widget=forms.TextInput(attrs={"placeholder": "Search by name, username, email or ID"}))
    role = forms.ChoiceField(label="Role", required=False, choices=[("", "All roles"), *roles.ROLE_CHOICES])
    status = forms.ChoiceField(label="Status", required=False, choices=[
        ("", "Active and inactive"), ("active", "Active"), ("inactive", "Inactive")])


class FilterForm(forms.Form):
    site = forms.ModelChoiceField(Site.objects.all(), required=False, empty_label="All sites")
    date_from = forms.DateField(required=False, label="From", widget=DateInput())
    date_to = forms.DateField(required=False, label="To", widget=DateInput())
    status = forms.ChoiceField(required=False, label="Approval", choices=[("", "All"), *Status.choices])
    mine = forms.BooleanField(required=False, label="Only my entries")
