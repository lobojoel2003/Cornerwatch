from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.auth.models import Group
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone

from cornerwatch.buildinfo import BuildInfo
from monuments.models import Monument, ReferenceLayer
from projects import roles
from projects.models import PerpetuationRequest, Project
from projects.services import match_project, send_perpetuation_request
from tests.conftest import SAMPLES

pytestmark = pytest.mark.django_db


def run(*args, **kwargs) -> str:
    out = StringIO()
    call_command(*args, stdout=out, **kwargs)
    return out.getvalue()


def test_import_commands_end_to_end():
    output = run("import_monuments", str(SAMPLES / "riverbend_monuments_shapefile.zip"))
    assert "100 created" in output
    output = run(
        "import_projects",
        str(SAMPLES / "paving_program_fy2026-27.geojson"),
        "--fiscal-year",
        "FY 2026-27",
    )
    assert "11 created" in output and "Matched" in output
    assert Project.objects.filter(stage=Project.Stage.IDENTIFIED).exists()
    output = run("match_projects")
    assert "Checked 11 open projects" in output
    output = run(
        "import_reference",
        str(SAMPLES / "paving_program_fy2026-27.geojson"),
        "--name",
        "Paving lines",
        "--color",
        "#333333",
    )
    assert ReferenceLayer.objects.get(name="Paving lines").features.count() > 11


def test_import_command_reports_file_errors(tmp_path):
    path = tmp_path / "x.csv"
    path.write_text("a,b\n1,2\n")
    with pytest.raises(CommandError, match="coordinates"):
        run("import_monuments", str(path))


def test_import_command_mapping(tmp_path):
    path = tmp_path / "m.csv"
    path.write_text("CODE,lon,lat\nZ-1,-120.96,37.55\n")
    run("import_monuments", str(path), "--map", "identifier=CODE", "--no-match")
    assert Monument.objects.filter(identifier="Z-1").exists()


def test_setup_roles_command(make_user):
    user = make_user("newbie")
    output = run("setup_roles", "--user", "newbie", "--role", roles.SURVEYOR)
    assert "Added newbie" in output
    assert user.groups.filter(name=roles.SURVEYOR).exists()
    assert (
        Group.objects.get(name=roles.COORDINATOR)
        .permissions.filter(codename="close_project")
        .exists()
    )
    with pytest.raises(CommandError):
        run("setup_roles", "--user", "newbie")
    with pytest.raises(CommandError):
        run("setup_roles", "--user", "ghost", "--role", roles.VIEWER)


def test_reminders(make_project, monuments):
    soon = make_project(number="SOON", start_in=5)
    match_project(soon)
    later = make_project(number="LATER", start_in=200)
    match_project(later)

    # Never requested: only listed unless --send-initial.
    assert "0 message(s) sent, 1 at risk" in run("cornerwatch_reminders")
    assert "Would send initial for SOON" in run(
        "cornerwatch_reminders", "--send-initial", "--dry-run"
    )
    run("cornerwatch_reminders", "--send-initial")
    assert len(mail.outbox) == 1

    # Requested recently: quiet until the interval has passed.
    run("cornerwatch_reminders")
    assert len(mail.outbox) == 1
    PerpetuationRequest.objects.update(sent_at=timezone.now() - timedelta(days=8))
    with override_settings(
        CORNERWATCH={
            **__import__("django.conf").conf.settings.CORNERWATCH,
            "COORDINATOR_EMAIL": "county@example.test",
        }
    ):
        output = run("cornerwatch_reminders")
    assert "Sent reminder for SOON" in output
    subjects = [m.subject for m in mail.outbox]
    assert any(s.startswith("Reminder:") for s in subjects)
    assert any("start soon" in s for s in subjects)
    assert PerpetuationRequest.objects.filter(kind="reminder").count() == 1


def test_reminders_skip_missing_email(make_project, monuments):
    project = make_project(number="NOMAIL", start_in=3, engineer_email="")
    match_project(project)
    output = run("cornerwatch_reminders", "--send-initial")
    assert "no engineer email" in output


def test_load_demo_and_samples(tmp_path):
    output = run("load_demo", "--password", "pw-demo-123")
    assert "Riverbend demo loaded" in output
    stages = set(Project.objects.values_list("stage", flat=True))
    assert {"identified", "requested", "referenced", "post", "ready", "closed", "clear"} <= stages
    # Loading twice is safe.
    run("load_demo", "--password", "pw-demo-123")
    assert Project.objects.count() == 12
    output = run("load_demo", "--write-samples", str(tmp_path))
    assert (tmp_path / "riverbend_monuments.csv").exists()
    assert (tmp_path / "paving_program_fy2026-27.geojson").exists()


def test_build_info_label():
    info = BuildInfo(
        version="1.2.3", build="42", commit="abcdef1234567890", built_at="", channel="release"
    )
    assert info.label == "v1.2.3 (build 42, abcdef123456)"
    assert info.as_dict()["label"] == info.label
    assert BuildInfo("1.0.0", "", "", "", "dev").label == "v1.0.0"


def test_request_counts_in_digest_template(make_project, monuments):
    project = make_project(number="DIGEST", start_in=2)
    match_project(project)
    send_perpetuation_request(project)
    assert project.requests.count() == 1
