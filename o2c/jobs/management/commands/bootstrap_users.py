import os
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

class Command(BaseCommand):
    help = "Create stable demo users from environment secrets without resetting passwords on redeploy."

    @transaction.atomic
    def handle(self, *args, **kwargs):
        for name in ("operator", "approver"):
            user, created = get_user_model().objects.get_or_create(username=name)
            if created:
                password = os.getenv("O2C_" + name.upper() + "_PASSWORD")
                if not password:
                    raise CommandError(f"Set O2C_{name.upper()}_PASSWORD.")
                user.set_password(password)
                user.save()
            codes = ["operate", "approve_price"] if name == "approver" else ["operate"]
            user.user_permissions.add(*(Permission.objects.get(content_type__app_label="workflow", codename=code) for code in codes))
        self.stdout.write("Demo roles ready.")
