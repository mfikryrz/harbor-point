import os
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Create stable demo users from environment secrets without resetting passwords on redeploy."

    @transaction.atomic
    def handle(self, *args, **kwargs):
        roles = {"operator": ["operate"], "approver": ["operate", "approve_price"]}
        if os.getenv("O2C_TESTER_PASSWORD"):
            roles["tester"] = ["simulate_email"]
        for name, codes in roles.items():
            user, created = get_user_model().objects.get_or_create(username=name)
            if created:
                password = os.getenv("O2C_" + name.upper() + "_PASSWORD")
                if not password:
                    raise CommandError(f"Set O2C_{name.upper()}_PASSWORD.")
                user.set_password(password)
                user.save()
            if name == "tester" and (
                user.is_staff or user.has_perm("workflow.operate") or user.has_perm("workflow.approve_price")
            ):
                raise CommandError("The tester account must be separate from operations.")
            user.user_permissions.add(
                *(Permission.objects.get(content_type__app_label="workflow", codename=code) for code in codes)
            )
        self.stdout.write("Demo roles ready.")
