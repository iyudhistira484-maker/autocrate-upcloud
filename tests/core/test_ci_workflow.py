"""Validasi berkas CI: bentuk YAML, pekerjaan wajib, dan tidak ada rahasia.

CI adalah satu-satunya tempat image Docker benar-benar di-build (tidak ada Docker
di lingkungan pengujian lokal), jadi berkas ini diperlakukan sebagai kode: salah
YAML atau job yang hilang berarti tidak ada yang menjaga rilis.
"""

from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


@pytest.fixture(scope="module")
def live() -> dict:
    return yaml.safe_load(LIVE_WORKFLOW.read_text())


def test_yaml_valid_dan_triggers_benar(workflow: dict) -> None:
    # `on` di YAML 1.1 terbaca sebagai boolean True; terima dua-duanya.
    triggers = workflow.get("on", workflow.get(True))
    assert "pull_request" in triggers
    assert triggers["push"]["branches"] == ["main"]


def test_pekerjaan_wajib_ada(workflow: dict) -> None:
    assert set(workflow["jobs"]) == {"test", "image", "deploy-files", "audit"}


def test_audit_dependensi_menjalankan_pip_audit(workflow: dict) -> None:
    langkah = workflow["jobs"]["audit"]["steps"]
    skrip = "\n".join(str(item.get("run", "")) for item in langkah)
    assert "pip-audit" in skrip
    assert "requirements.txt" in skrip


def test_image_dibangun_setelah_tes_lulus(workflow: dict) -> None:
    assert workflow["jobs"]["image"]["needs"] == "test"


def test_tidak_memakai_rahasia_repo(workflow: dict) -> None:
    """CI harus bisa jalan di fork & PR dari luar tanpa konfigurasi rahasia."""
    assert "${{ secrets." not in WORKFLOW.read_text()


def test_hak_akses_hanya_baca(workflow: dict) -> None:
    assert workflow["permissions"] == {"contents": "read"}


def test_job_image_memprob_kesehatan_dan_non_root(workflow: dict) -> None:
    steps = workflow["jobs"]["image"]["steps"]
    text = "\n".join(
        " ".join(
            str(step.get(key, "")) for key in ("uses", "run", "with")
        )
        for step in steps
    )
    assert "docker/build-push-action" in text
    assert "/healthz" in text
    assert "/readyz" in text
    assert "id -u" in text  # memastikan container tidak jalan sebagai root


def test_setiap_job_yang_menjalankan_pytest_memasang_requirements(workflow: dict) -> None:
    """Pytest selalu memuat `tests/conftest.py`, yang mengimpor httpx + aplikasi.

    Kegagalan run pertama: job `deploy-files` hanya memasang pytest + PyYAML,
    sehingga koleksi tes mati dengan `ModuleNotFoundError: httpx`.
    """
    for name, job in workflow["jobs"].items():
        teks = "\n".join(str(step.get("run", "")) for step in job["steps"])
        if "pytest" not in teks:
            continue
        assert "requirements-dev.txt" in teks or "requirements.txt" in teks, (
            f"job {name} menjalankan pytest tanpa memasang dependensi runtime"
        )


LIVE_WORKFLOW = ROOT / ".github" / "workflows" / "live-probe.yml"


def test_workflow_live_hanya_manual_dan_tetap_baca_saja(live: dict) -> None:
    """Uji ke akun nyata tidak boleh berjalan sendiri pada push/PR."""
    trigger = live.get("on", live.get(True))
    assert set(trigger) == {"workflow_dispatch"}


def test_workflow_live_tidak_mencetak_token(live: dict) -> None:
    run_text = "\n".join(str(step.get("run", "")) for step in live["jobs"]["live-probe"]["steps"])
    assert "echo $UPCLOUD_API_TOKEN" not in run_text
    assert "print(os.environ" not in run_text


@pytest.mark.parametrize("path", ["ci.yml", "live-probe.yml"])
def test_action_tidak_berbasis_node_20(path: str) -> None:
    """Node 20 deprecated di runner; versi aksi harus yang lebih baru."""
    text = (ROOT / ".github" / "workflows" / path).read_text()
    for usang in ("actions/checkout@v4", "actions/setup-python@v5",
                  "docker/setup-buildx-action@v3", "docker/build-push-action@v6",
                  "actions/upload-artifact@v4"):
        assert usang not in text, f"{path} masih memakai {usang} (Node 20)"


# ---------------------------------------------------------------------------
# Workflow rilis (tag v*)
# ---------------------------------------------------------------------------
RELEASE = ROOT / ".github" / "workflows" / "release.yml"


@pytest.fixture(scope="module")
def rilis() -> dict:
    import yaml

    return yaml.safe_load(RELEASE.read_text(encoding="utf-8"))


def test_workflow_rilis_hanya_untuk_tag_v(rilis: dict) -> None:
    triggers = rilis.get("on", rilis.get(True))
    assert triggers["push"]["tags"] == ["v*"]


def test_rilis_perlu_hak_tulis_paket_dan_release(rilis: dict) -> None:
    assert rilis["permissions"] == {"contents": "write", "packages": "write"}


def test_image_dibangun_setelah_verifikasi(rilis: dict) -> None:
    assert rilis["jobs"]["image"]["needs"] == "verifikasi"
    assert rilis["jobs"]["release"]["needs"] == ["verifikasi", "image"]


def test_rilis_memeriksa_versi_sama_dengan_tag(rilis: dict) -> None:
    langkah = rilis["jobs"]["verifikasi"]["steps"]
    skrip = "\n".join(str(item.get("run", "")) for item in langkah)
    assert "pyproject.toml" in skrip
    assert "cli version" in skrip


def test_image_rilis_multi_arch(rilis: dict) -> None:
    langkah = rilis["jobs"]["image"]["steps"]
    build = next(item for item in langkah if "build-push" in str(item.get("uses", "")))
    assert "linux/amd64" in build["with"]["platforms"]
    assert "linux/arm64" in build["with"]["platforms"]
    assert build["with"]["push"] is True


def test_release_memakai_catatan_dari_changelog(rilis: dict) -> None:
    langkah = rilis["jobs"]["release"]["steps"]
    skrip = "\n".join(str(item.get("run", "")) for item in langkah)
    assert "CHANGELOG.md" in skrip


# ---------------------------------------------------------------------------
# Dependabot
# ---------------------------------------------------------------------------
DEPENDABOT = ROOT / ".github" / "dependabot.yml"


@pytest.fixture(scope="module")
def dependabot() -> dict:
    import yaml

    return yaml.safe_load(DEPENDABOT.read_text(encoding="utf-8"))


def test_dependabot_memantau_pip_actions_dan_docker(dependabot: dict) -> None:
    ekosistem = {item["package-ecosystem"] for item in dependabot["updates"]}
    assert ekosistem == {"pip", "github-actions", "docker"}


def test_dependabot_mingguan_untuk_pip(dependabot: dict) -> None:
    pip = next(item for item in dependabot["updates"] if item["package-ecosystem"] == "pip")
    assert pip["schedule"]["interval"] == "weekly"
    assert pip["open-pull-requests-limit"] <= 5


def test_dependabot_mengelompokkan_patch_minor(dependabot: dict) -> None:
    pip = next(item for item in dependabot["updates"] if item["package-ecosystem"] == "pip")
    grup = pip["groups"]["patch-dan-minor"]
    assert set(grup["update-types"]) == {"patch", "minor"}
