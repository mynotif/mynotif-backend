"""Bootstrap a synthetic dataset exclusively in the local Docker demo database."""

import os
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from nurse.models import Nurse, Patient, Prescription

DEMO_DATABASE_PATH = "/var/lib/ordopro-demo/db.sqlite3"
DEMO_EMAIL = "demo@example.invalid"
DEMO_WEB_EMAIL = "demo@example.test"
DEMO_PASSWORD = "OrdoPro-demo-local-293"
PATIENT_COUNT = 150
PRESCRIPTION_END_DAY_OFFSETS = (-14, 3, 45, 120)


def require_demo_database():
    if os.environ.get("ORDOPRO_SEED_DEMO") != "1" or not settings.DEBUG:
        raise CommandError("Demo seeding requires ORDOPRO_SEED_DEMO=1 and DEBUG=True.")
    database = connection.settings_dict
    if database["ENGINE"] != "django.db.backends.sqlite3" or str(
        database["NAME"]
    ) != str(DEMO_DATABASE_PATH):
        raise CommandError("Demo seeding requires the dedicated local SQLite database.")


def demo_patient_details(fake, index):
    """Return five demo-only fields; index is the patient's 1-based position."""
    # Zero prefixes deliberately exclude routable numbers and valid health IDs.
    return {
        "street": fake.street_address()[:30],
        "zip_code": fake.postcode(),
        "phone": f"0000000{index:03d}",
        "health_card_number": f"00{index:013d}",
        "ss_provider_code": f"000000{index:03d}",
    }


def create_demo_user(email):
    return get_user_model().objects.create_user(
        username=email,
        email=email,
        password=DEMO_PASSWORD,
        first_name="Démo",
        last_name="OrdoPro",
    )


def create_demo_data():
    # Faker is intentionally optional in the default production image.
    from faker import Faker

    fake = Faker("fr_FR")
    nurse = Nurse.objects.create(user=create_demo_user(DEMO_EMAIL))
    patients = Patient.objects.bulk_create(
        [
            Patient(
                firstname=fake.first_name()[:30],
                lastname=fake.last_name()[:30],
                city=fake.city()[:300],
                birthday=fake.date_of_birth(minimum_age=18, maximum_age=95),
                **demo_patient_details(fake, index),
            )
            for index in range(1, PATIENT_COUNT + 1)
        ]
    )
    nurse.patients.add(*patients)
    today = timezone.localdate()
    Prescription.objects.bulk_create(
        [
            Prescription(
                patient=patient,
                prescribing_doctor=f"Dr Démonstration {index + 1}",
                start_date=today - timedelta(days=30 * (index + 1)),
                end_date=today + timedelta(days=end_day_offset),
            )
            for patient in patients
            for index, end_day_offset in enumerate(PRESCRIPTION_END_DAY_OFFSETS)
        ]
    )


def create_demo_web_account():
    if (
        get_user_model()
        .objects.filter(
            Q(username__iexact=DEMO_WEB_EMAIL) | Q(email__iexact=DEMO_WEB_EMAIL)
        )
        .exists()
    ):
        return

    demo_nurse = (
        Nurse.objects.select_related("user")
        .filter(
            user__username=DEMO_EMAIL,
            user__email=DEMO_EMAIL,
            user__is_active=True,
            user__is_staff=False,
            user__is_superuser=False,
        )
        .first()
    )
    # Guard against assigning a seeded password to data owned by an edited account.
    if demo_nurse is None or not check_password(
        DEMO_PASSWORD, demo_nurse.user.password
    ):
        return

    browser_nurse = Nurse.objects.create(user=create_demo_user(DEMO_WEB_EMAIL))
    browser_nurse.patients.add(*demo_nurse.patients.values_list("pk", flat=True))


class Command(BaseCommand):
    help = "Initialize synthetic patients and prescriptions in the local Docker demo."

    def handle(self, *args, **options):
        require_demo_database()
        with transaction.atomic():
            # The API username is the durable marker for the synthetic dataset.
            seeded = get_user_model().objects.filter(username=DEMO_EMAIL).exists()
            if not seeded:
                create_demo_data()
            if os.environ.get("ORDOPRO_DEMO_WEB_LOGIN") == "1":
                create_demo_web_account()
        if seeded:
            self.stdout.write("Demo account already exists; data preserved.")
        else:
            self.stdout.write(
                self.style.SUCCESS("Demo initialized: 150 patients, 600 prescriptions.")
            )
