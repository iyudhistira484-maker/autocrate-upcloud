"""Test validasi input bersama."""

from __future__ import annotations

import pytest

from app.core.errors import ValidationError
from app.core.validation import (
    normalize_hostname,
    validate_plan_name,
    validate_preset_name,
    validate_ssh_public_keys,
    validate_storage_size,
    validate_title,
    validate_uuid_v4,
    validate_zone_id,
)

ED25519 = "ssh-ed25519 eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg= uji@local"
RSA = "ssh-rsa eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5eXl5 uji@local"


# ---------------------------------------------------------------------------
# Hostname
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "value,expected",
    [
        ("App-1.Example.com", "app-1.example.com"),
        ("  web-1  ", "web-1"),
        ("app-1.example.com.", "app-1.example.com"),
        ("a", "a"),
        ("a-b-c.example.co.id", "a-b-c.example.co.id"),
    ],
)
def test_hostname_valid(value: str, expected: str) -> None:
    assert normalize_hostname(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "app_1.example.com",
        "app 1.example.com",
        "-app.example.com",
        "app-.example.com",
        ".app.example.com",
        "app..example.com",
        "app.example.com..",
        "app.example.123",
        "x" * 64 + ".com",
        "a" * 250 + ".com",
    ],
)
def test_hostname_tidak_valid(value: str) -> None:
    with pytest.raises(ValidationError):
        normalize_hostname(value)


def test_hostname_pesan_menyebut_field() -> None:
    with pytest.raises(ValidationError) as excinfo:
        normalize_hostname("")
    assert excinfo.value.field == "hostname"


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
def test_storage_size_rentang() -> None:
    assert validate_storage_size("25") == 25
    assert validate_storage_size(25, minimum=4) == 25
    assert validate_storage_size("10") == 10


@pytest.mark.parametrize("value", ["9", 0, -5, "abc", "", "10.5", None])
def test_storage_size_tidak_valid(value) -> None:
    with pytest.raises(ValidationError):
        validate_storage_size(value)


def test_storage_size_minimum_mengikuti_template() -> None:
    with pytest.raises(ValidationError) as excinfo:
        validate_storage_size(20, minimum=30)
    assert "minimal 30 GB" in excinfo.value.message


def test_storage_size_maksimum() -> None:
    with pytest.raises(ValidationError):
        validate_storage_size(5000)


# ---------------------------------------------------------------------------
# SSH key
# ---------------------------------------------------------------------------
def test_ssh_key_valid_dinormalisasi() -> None:
    keys = validate_ssh_public_keys([f"  {ED25519}  ", "", RSA])
    assert keys[0] == ED25519
    assert keys[1] == RSA


def test_ssh_key_kosong_menghasilkan_tuple_kosong() -> None:
    assert validate_ssh_public_keys([]) == ()
    assert validate_ssh_public_keys(["", "  "]) == ()


@pytest.mark.parametrize(
    "value",
    [
        "ssh-ed25519",
        "ssh-unknown eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg=",
        "ssh-ed25519 bukan-base64!!",
        "ssh-ed25519 eHh4",
    ],
)
def test_ssh_key_tidak_valid(value: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        validate_ssh_public_keys([value])
    assert excinfo.value.field == "ssh_public_keys"


def test_ssh_key_duplikat_ditolak() -> None:
    with pytest.raises(ValidationError):
        validate_ssh_public_keys([ED25519, ED25519])


def test_ssh_key_maksimum_32() -> None:
    keys = [ED25519.replace("uji@local", f"uji{i}@local") for i in range(33)]
    with pytest.raises(ValidationError):
        validate_ssh_public_keys(keys)


def test_ssh_rsa_terlalu_pendek_ditolak() -> None:
    pendek = "ssh-rsa " + "eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg="
    with pytest.raises(ValidationError):
        validate_ssh_public_keys([pendek])


# ---------------------------------------------------------------------------
# Lain-lain
# ---------------------------------------------------------------------------
def test_uuid_v4() -> None:
    assert validate_uuid_v4("00A1B2C3-D4E5-4F60-8A7B-0123456789AB") == "00a1b2c3-d4e5-4f60-8a7b-0123456789ab"
    for value in ("bukan-uuid", "00a1b2c3-d4e5-1f60-8a7b-0123456789ab", ""):
        with pytest.raises(ValidationError):
            validate_uuid_v4(value)


def test_zone_id() -> None:
    assert validate_zone_id("FI-HEL1") == "fi-hel1"
    for value in ("fi_hel1", "-hel1", "fi-hel1-", ""):
        with pytest.raises(ValidationError):
            validate_zone_id(value)


def test_plan_name() -> None:
    assert validate_plan_name(" 1xCPU-1GB ") == "1xCPU-1GB"
    assert validate_plan_name("CLOUDNATIVE-2xCPU-8GB") == "CLOUDNATIVE-2xCPU-8GB"
    assert validate_plan_name("DEV-1xCPU-4GB") == "DEV-1xCPU-4GB"
    for value in ("-x", "plan dengan spasi", "", "-", "plan/aneh"):
        with pytest.raises(ValidationError):
            validate_plan_name(value)


def test_title_dan_preset_name() -> None:
    assert validate_title("  Web   Produksi ") == "Web Produksi"
    with pytest.raises(ValidationError):
        validate_title("   ")
    with pytest.raises(ValidationError):
        validate_title("x" * 101)

    assert validate_preset_name("  Server kecil ") == "Server kecil"
    with pytest.raises(ValidationError):
        validate_preset_name("a")
    with pytest.raises(ValidationError):
        validate_preset_name("x" * 61)
