"""Exercise the v1 patient API with PostgreSQL enforcing association RLS."""

from uuid import uuid4

import pytest
from django.contrib.auth.models import User
from django.db import connection, transaction
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from nurse.models import Nurse, Patient

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(connection.vendor != "postgresql", reason="PostgreSQL only"),
]


@pytest.fixture
def patient_reader():
    role = connection.ops.quote_name(f"patient_v1_{uuid4().hex}")
    with connection.cursor() as cursor:
        cursor.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        if not cursor.fetchone()[0]:
            pytest.skip("Synthetic role requires a disposable superuser DB")
        cursor.execute(f"CREATE ROLE {role} NOSUPERUSER NOBYPASSRLS NOLOGIN")
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"GRANT USAGE ON SCHEMA public TO {role}")
            cursor.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {role}")
            cursor.execute(f"SET ROLE {role}")
            cursor.execute(
                "SELECT rolsuper, rolbypassrls FROM pg_roles "
                "WHERE rolname = current_user"
            )
            assert cursor.fetchone() == (False, False)
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("RESET ROLE")
            cursor.execute(f"DROP OWNED BY {role}")
            cursor.execute(f"DROP ROLE {role}")


def assert_no_patient_context():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT nullif(current_setting('ordopro.patient_user_id', true), '')"
        )
        assert cursor.fetchone() == (None,)
        cursor.execute("SELECT count(*) FROM nurse_nurse_patients")
        assert cursor.fetchone() == (0,)


def test_patient_reads_use_authenticated_owner_and_restore_scope(request):
    client = APIClient()
    password = "Synthetic-patient-v1-231!"
    a = User.objects.create_user(username="a@example.invalid", password=password)
    b = User.objects.create_user(username="b@example.invalid", password=password)
    own = Patient.objects.create(firstname="Alice", lastname="Fictive")
    other = Patient.objects.create(firstname="Bob", lastname="Fictif")
    shared = Patient.objects.create(firstname="Partage", lastname="Fictif")
    Nurse.objects.create(user=a).patients.add(own, shared)
    Nurse.objects.create(user=b).patients.add(other, shared)
    legacy = Token.objects.create(user=b).key
    issued = client.post(
        "/api/v2/auth/sessions/",
        {"email": a.username, "password": password},
        format="json",
    )
    assert issued.status_code == 201
    bearer = issued.data["access_token"]

    request.getfixturevalue("patient_reader")
    sql_connection = connection.connection
    assert_no_patient_context()
    endpoint = "/api/v1/patient/"
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {bearer}")
    with transaction.atomic():
        response = client.get(endpoint)
        assert response.status_code == 200
        assert {patient["id"] for patient in response.data} == {own.pk, shared.pk}
        assert_no_patient_context()
        assert client.get(f"{endpoint}{other.pk}/").status_code == 404
        assert_no_patient_context()
    assert client.head(f"{endpoint}{own.pk}/").status_code == 200
    denied = client.patch(f"{endpoint}{other.pk}/", {"firstname": "Denied"})
    assert denied.status_code == 404

    client.credentials()
    assert client.get(endpoint).status_code == 401
    client.credentials(HTTP_AUTHORIZATION=f"Token {legacy}")
    response = client.get(endpoint)
    assert response.status_code == 200
    assert {patient["id"] for patient in response.data} == {other.pk, shared.pk}
    assert client.get(f"{endpoint}{own.pk}/").status_code == 404
    assert connection.connection is sql_connection
    assert_no_patient_context()
