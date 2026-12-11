from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse


class ForcePasswordChangeMiddleware:
    """
    Someone whose password was set by an Admin (with "ask them to choose their own" ticked)
    can only reach the change-password page and sign out until they choose their own password.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            profile = getattr(user, "profile", None)  # None for a user who has no profile yet
            if profile is not None and profile.must_change_password:
                allowed = (reverse("change_password"), reverse("logout"))
                if request.path not in allowed and not request.path.startswith(("/static/", "/media/")):
                    messages.info(request, "Please choose your own password before you continue.")
                    return redirect("change_password")
        return self.get_response(request)
