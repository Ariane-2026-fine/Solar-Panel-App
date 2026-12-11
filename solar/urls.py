from django.urls import path

from . import views, views_users

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("report/", views.daily_report, name="daily_report"),
    path("logbook/", views.logbook, name="logbook"),
    path("approvals/", views.approvals, name="approvals"),
    path("approvals/<str:kind>/bulk-approve/", views.review_bulk, name="review_bulk"),
    path("approvals/<str:kind>/<int:pk>/<str:decision>/", views.review, name="review"),
    path("cleaning/<int:pk>/resubmit/", views.cleaning_resubmit, name="cleaning_resubmit"),
    path("readings/<int:pk>/resubmit/", views.reading_resubmit, name="reading_resubmit"),
    path("cleaning/", views.cleaning_list, name="cleaning_list"),
    path("cleaning/new/", views.cleaning_new, name="cleaning_new"),
    path("cleaning/<int:pk>/", views.cleaning_detail, name="cleaning_detail"),
    path("cleaning/<int:pk>/delete/", views.cleaning_delete, name="cleaning_delete"),
    path("cleaning/export/", views.cleaning_export, name="cleaning_export"),
    path("readings/", views.reading_list, name="reading_list"),
    path("readings/new/", views.reading_new, name="reading_new"),
    path("readings/<int:pk>/edit/", views.reading_edit, name="reading_edit"),
    path("readings/<int:pk>/delete/", views.reading_delete, name="reading_delete"),
    path("readings/export/", views.reading_export, name="reading_export"),
    path("users/", views_users.user_list, name="user_list"),
    path("users/add/", views_users.user_add, name="user_add"),
    path("users/<int:pk>/", views_users.user_edit, name="user_edit"),
    path("users/<int:pk>/set-password/", views_users.user_set_password, name="user_set_password"),
    path("account/password/", views_users.change_password, name="change_password"),
]
