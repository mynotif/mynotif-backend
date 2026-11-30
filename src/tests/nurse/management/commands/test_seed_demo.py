"""Behavioral contract for the opt-in, local-only demo bootstrap."""

import re
from collections import Counter, defaultdict
from importlib import import_module
from unittest.mock import Mock, patch

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.models import Count
from django.db.models.query import QuerySet
from rest_framework.test import APIClient

from nurse.models import Nurse, Patient, Prescription
from nurse.patient_search import normalize_patient_search

pytestmark = pytest.mark.django_db
DEMO_EMAIL = "demo@example.invalid"
DEMO_WEB_EMAIL = "demo@example.test"
DEMO_PASSWORD = "OrdoPro-demo-local-293"


@pytest.fixture
def demo_environment(settings, monkeypatch):
    command = import_module("nurse.management.commands.seed_demo")
    assert str(command.DEMO_DATABASE_PATH) == "/var/lib/ordopro-demo/db.sqlite3"
    settings.DEBUG = True
    monkeypatch.setenv("ORDOPRO_SEED_DEMO", "1")
    monkeypatch.delenv("ORDOPRO_DEMO_WEB_LOGIN", raising=False)
    monkeypatch.setattr(command, "DEMO_DATABASE_PATH", connection.settings_dict["NAME"])
    return command


def counts():
    return tuple(
        model.objects.count()
        for model in (get_user_model(), Nurse, Patient, Prescription)
    )


def test_seed_creates_linked_synthetic_data_and_normal_account(demo_environment):
    call_command("seed_demo")

    user = get_user_model().objects.get(username=DEMO_EMAIL)
    assert user.email == DEMO_EMAIL
    assert user.is_active and not user.is_staff and not user.is_superuser
    assert user.check_password(DEMO_PASSWORD)
    assert user.password != DEMO_PASSWORD
    assert not user.groups.exists() and not user.user_permissions.exists()
    assert counts() == (1, 1, 150, 600)
    assert user.nurse.patients.count() == 150
    assert set(
        Patient.objects.annotate(total=Count("prescription")).values_list(
            "total", flat=True
        )
    ) == {4}
    for patient in user.nurse.patients.all():
        assert patient.firstname and patient.lastname and patient.city
        assert patient.birthday is not None
        assert patient.street and len(patient.street) <= 30
        assert re.fullmatch(r"[0-9]{5}", patient.zip_code)
        assert re.fullmatch(r"0000000[0-9]{3}", patient.phone)
        assert re.fullmatch(r"00[0-9]{13}", patient.health_card_number)
        assert re.fullmatch(r"000000[0-9]{3}", patient.ss_provider_code)
        for field in ("firstname", "lastname", "city", "phone"):
            assert getattr(patient, f"search_{field}") == normalize_patient_search(
                getattr(patient, field)
            )
    for field in ("phone", "health_card_number", "ss_provider_code"):
        assert len(set(user.nurse.patients.values_list(field, flat=True))) == 150
    for prescription in Prescription.objects.all():
        assert prescription.prescribing_doctor
        assert not prescription.email_doctor and not prescription.photo_prescription
        assert prescription.start_date <= prescription.end_date
    assert not user.nurse.phone and not user.nurse.address


@pytest.mark.parametrize(
    ("index", "phone", "health_card_number", "ss_provider_code"),
    [
        (1, "0000000001", "000000000000001", "000000001"),
        (150, "0000000150", "000000000000150", "000000150"),
    ],
)
def test_patient_details_only_supply_five_synthetic_fields(
    demo_environment, index, phone, health_card_number, ss_provider_code
):
    fake = Mock()
    fake.street_address.return_value = "12 rue de la Démonstration très longue"
    fake.postcode.return_value = "75001"

    assert demo_environment.demo_patient_details(fake, index) == {
        "street": "12 rue de la Démonstration trè",
        "zip_code": "75001",
        "phone": phone,
        "health_card_number": health_card_number,
        "ss_provider_code": ss_provider_code,
    }
    fake.street_address.assert_called_once_with()
    fake.postcode.assert_called_once_with()


def test_seed_performs_no_network_calls(demo_environment):
    with (
        patch(
            "socket.create_connection", side_effect=AssertionError("Network forbidden")
        ) as create_connection,
        patch(
            "socket.socket.connect", side_effect=AssertionError("Network forbidden")
        ) as connect,
    ):
        call_command("seed_demo")
    create_connection.assert_not_called()
    connect.assert_not_called()
    assert counts() == (1, 1, 150, 600)


def test_demo_credentials_authenticate_and_read_private_data(demo_environment):
    call_command("seed_demo")
    client = APIClient()
    response = client.post(
        "/api/v2/auth/sessions/",
        {"email": DEMO_EMAIL, "password": DEMO_PASSWORD},
        format="json",
    )
    assert response.status_code == 201
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
    patients = client.get("/api/v2/patients/?page_size=100")
    assert patients.status_code == 200
    assert patients.data["count"] == 150
    second_page = client.get("/api/v2/patients/?page_size=100&page=2")
    assert second_page.status_code == 200
    ids = {
        item["id"] for item in patients.data["results"] + second_page.data["results"]
    }
    assert ids == set(Patient.objects.values_list("pk", flat=True))
    patient_id = min(ids)
    patient = Patient.objects.get(pk=patient_id)
    detail = client.get(f"/api/v1/patient/{patient_id}/")
    assert detail.status_code == 200
    for field in (
        "street",
        "zip_code",
        "phone",
        "health_card_number",
        "ss_provider_code",
    ):
        assert detail.data[field] == getattr(patient, field)
    assert detail.data["birthday"] == patient.birthday.isoformat()
    prescriptions = client.get(f"/api/v2/patients/{patient_id}/prescriptions/")
    assert prescriptions.status_code == 200
    assert prescriptions.data["count"] == 4

    # The browser's filters use these two flags returned by the existing v1 list.
    prescription_list = client.get("/api/v1/prescription/")
    assert prescription_list.status_code == 200
    status_counts_by_patient = defaultdict(Counter)
    for item in prescription_list.data:
        status = (item["is_valid"], item["expiring_soon"])
        status_counts_by_patient[item["patient"]][status] += 1

    assert status_counts_by_patient.keys() == ids
    for counts_by_status in status_counts_by_patient.values():
        assert counts_by_status == {
            (False, False): 1,
            (True, True): 1,
            (True, False): 2,
        }


@pytest.mark.parametrize("legacy_volume", [False, True])
def test_web_account_accesses_the_original_demo_dataset(
    demo_environment, monkeypatch, legacy_volume
):
    if legacy_volume:
        monkeypatch.setenv("ORDOPRO_DEMO_WEB_LOGIN", "true")
        call_command("seed_demo")
        assert counts() == (1, 1, 150, 600)
        patient = Patient.objects.first()
        patient.firstname = "Edited"
        patient.save(update_fields=["firstname"])

    monkeypatch.setenv("ORDOPRO_DEMO_WEB_LOGIN", "1")
    call_command("seed_demo")

    demo = get_user_model().objects.get(username=DEMO_EMAIL)
    browser = get_user_model().objects.get(username=DEMO_WEB_EMAIL)
    assert browser.email == DEMO_WEB_EMAIL
    assert browser.is_active and not browser.is_staff and not browser.is_superuser
    assert demo.check_password(DEMO_PASSWORD)
    assert counts() == (2, 2, 150, 600)
    assert set(browser.nurse.patients.values_list("pk", flat=True)) == set(
        demo.nurse.patients.values_list("pk", flat=True)
    )
    if legacy_volume:
        assert browser.nurse.patients.get(pk=patient.pk).firstname == "Edited"

    client = APIClient()
    login = client.post(
        "/api/v2/auth/sessions/",
        {"email": DEMO_WEB_EMAIL, "password": DEMO_PASSWORD},
        format="json",
    )
    assert login.status_code == 201
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access_token']}")
    prescriptions = client.get("/api/v1/prescription/")
    assert prescriptions.status_code == 200
    assert {item["id"] for item in prescriptions.data} == set(
        Prescription.objects.values_list("pk", flat=True)
    )

    call_command("seed_demo")

    assert counts() == (2, 2, 150, 600)
    assert browser.nurse.patients.count() == 150


@pytest.mark.parametrize(
    ("username", "email"),
    [(DEMO_WEB_EMAIL, "other@example.test"), ("existing", DEMO_WEB_EMAIL.upper())],
)
def test_web_seed_leaves_an_existing_browser_identity_untouched(
    demo_environment, monkeypatch, username, email
):
    call_command("seed_demo")
    existing = get_user_model().objects.create_user(
        username=username, email=email, password="Existing-password-293"
    )
    original_email = existing.email
    existing_nurse = Nurse.objects.create(user=existing)
    patient = Patient.objects.create(firstname="Existing", lastname="Patient")
    existing_nurse.patients.add(patient)
    monkeypatch.setenv("ORDOPRO_DEMO_WEB_LOGIN", "1")

    call_command("seed_demo")

    existing.refresh_from_db()
    assert existing.email == original_email
    assert existing.check_password("Existing-password-293")
    assert list(existing_nurse.patients.values_list("pk", flat=True)) == [patient.pk]
    assert counts() == (2, 2, 151, 600)


@pytest.mark.parametrize("has_nurse", [False, True])
def test_web_seed_does_not_share_an_unrecognized_legacy_account(
    demo_environment, monkeypatch, has_nurse
):
    password = "Existing-password-293" if has_nurse else DEMO_PASSWORD
    demo = get_user_model().objects.create_user(
        username=DEMO_EMAIL, email=DEMO_EMAIL, password=password
    )
    if has_nurse:
        patient = Patient.objects.create(firstname="Existing", lastname="Patient")
        Nurse.objects.create(user=demo).patients.add(patient)
    monkeypatch.setenv("ORDOPRO_DEMO_WEB_LOGIN", "1")

    call_command("seed_demo")

    demo.refresh_from_db()
    assert demo.check_password(password)
    assert counts() == (1, int(has_nurse), int(has_nurse), 0)


def test_rerun_preserves_existing_data_and_demo_edits(demo_environment):
    outsider = get_user_model().objects.create_user(username="existing@example.invalid")
    nurse = Nurse.objects.create(user=outsider)
    patient = Patient.objects.create(firstname="Existing", lastname="Patient")
    nurse.patients.add(patient)
    call_command("seed_demo")
    demo = get_user_model().objects.get(username=DEMO_EMAIL)
    demo.set_password("Edited-demo-password-293")
    demo.save()
    edited_patient = demo.nurse.patients.first()
    edited_patient.firstname = "Edited"
    edited_patient.save()
    prescription = Prescription.objects.filter(patient=edited_patient).first()
    prescription.prescribing_doctor = "Edited doctor"
    prescription.save()
    before = {
        model: list(model.objects.order_by("pk").values())
        for model in (
            get_user_model(),
            Nurse,
            Patient,
            Prescription,
            Nurse.patients.through,
        )
    }

    call_command("seed_demo")

    assert counts() == (2, 2, 151, 600)
    for model, rows in before.items():
        assert list(model.objects.order_by("pk").values()) == rows


def test_existing_reserved_account_is_never_overwritten(demo_environment):
    user = get_user_model().objects.create_user(
        username=DEMO_EMAIL, email=DEMO_EMAIL, password="Existing-password-293"
    )
    original = dict(get_user_model().objects.values().get(pk=user.pk))

    call_command("seed_demo")

    assert counts() == (1, 0, 0, 0)
    assert get_user_model().objects.values().get(pk=user.pk) == original


@pytest.mark.parametrize("opt_in", [None, "", "0", "true"])
def test_seed_requires_exact_opt_in_before_writing(
    demo_environment, monkeypatch, opt_in
):
    if opt_in is None:
        monkeypatch.delenv("ORDOPRO_SEED_DEMO")
    else:
        monkeypatch.setenv("ORDOPRO_SEED_DEMO", opt_in)
    with pytest.raises(CommandError):
        call_command("seed_demo")
    assert counts() == (0, 0, 0, 0)


def test_seed_refuses_debug_disabled_before_writing(demo_environment, settings):
    settings.DEBUG = False
    with pytest.raises(CommandError):
        call_command("seed_demo")
    assert counts() == (0, 0, 0, 0)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("ENGINE", "django.db.backends.postgresql"),
        ("NAME", "/tmp/not-the-demo.sqlite3"),
    ],
)
def test_seed_refuses_other_databases_before_writing(
    demo_environment, monkeypatch, key, value
):
    with monkeypatch.context() as database_patch:
        database_patch.setitem(connection.settings_dict, key, value)
        with pytest.raises(CommandError):
            call_command("seed_demo")
    assert counts() == (0, 0, 0, 0)


def test_seed_rolls_back_all_rows_if_prescription_insert_fails(
    demo_environment, monkeypatch
):
    original_insert = QuerySet._insert

    def fail_prescription_insert(queryset, *args, **kwargs):
        if queryset.model is Prescription:
            assert Patient.objects.count() == 150
            raise RuntimeError("Synthetic prescription insert failure")
        return original_insert(queryset, *args, **kwargs)

    monkeypatch.setattr(QuerySet, "_insert", fail_prescription_insert)
    with pytest.raises(
        (RuntimeError, CommandError), match="Synthetic prescription insert failure"
    ):
        call_command("seed_demo")
    assert counts() == (0, 0, 0, 0)
