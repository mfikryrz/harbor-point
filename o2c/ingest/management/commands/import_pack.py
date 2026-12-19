import json
from pathlib import Path
from sqlite3 import DatabaseError as SQLiteError
from zipfile import BadZipFile

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from o2c.ingest.loader import load_pack


class Command(BaseCommand):
    help = "Seed the ERP snapshot and inbox. Re-importing the same pack is an idempotent no-op."

    def add_arguments(self, parser):
        parser.add_argument("pack", nargs="?")
        parser.add_argument("--path", dest="path")

    def handle(self, *args, **options):
        path = options.get("path") or options.get("pack") or Path(settings.BASE_DIR) / "harbor_point_data_pack.zip"
        try:
            result = load_pack(path)
        except (OSError, SQLiteError, BadZipFile, KeyError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps({
            "status": "imported" if result.created else "already_imported",
            "snapshot": result.digest, "counts": result.counts,
        }, sort_keys=True))
