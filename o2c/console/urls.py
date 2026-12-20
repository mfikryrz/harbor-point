from django.urls import path

from . import tester, views

app_name = "console"

urlpatterns = [
    path("", views.inbox, name="inbox"),
    path("login/", views.ConsoleLogin.as_view(), name="login"),
    path("logout/", views.sign_out, name="logout"),
    path("emails/<str:email_id>/", views.email_detail, name="email"),
    path("orders/<str:so_number>/", views.order_detail, name="order"),
    path("cases/<int:pk>/", views.case_detail, name="case"),
    path("proposals/<int:pk>/edit/", views.edit, name="edit"),
    path("proposals/<int:pk>/reference-price/", views.draft_reference, name="draft_reference"),
    path("proposals/<int:pk>/receipt/", views.receipt, name="receipt"),
    path("proposals/<int:pk>/question/", views.question, name="question"),
    path("proposals/<int:pk>/question/<int:question_id>/close/", views.question, name="close_question"),
    path("tester/", tester.home, name="tester"),
    path("tester/emails/", tester.library, name="tester_library"),
    path("tester/new/", tester.compose, name="tester_compose"),
    path("tester/deliveries/<int:pk>/reply/", tester.reply, name="tester_reply"),
    path("proposals/<int:pk>/<str:command>/", views.command, name="command"),
    path("cases/<int:pk>/report/", views.report, name="report"),
    path("pricing/", views.pricing, name="pricing"),
    path("mailbox/", views.mailbox, name="mailbox"),
    path("activity/", views.activity, name="activity"),
    path("controls/jobs/<int:pk>/retry/", views.retry_job, name="retry_job"),
    path("controls/", views.controls, name="controls"),
]
