"""Test pemetaan error UpCloud → pesan aman untuk pengguna."""

from __future__ import annotations

import pytest

from app.core.errors import (
    UpCloudAuthError,
    UpCloudBadRequestError,
    UpCloudConflictError,
    UpCloudError,
    UpCloudForbiddenError,
    UpCloudNotFoundError,
    UpCloudPaymentError,
    UpCloudRateLimitError,
    UpCloudUnavailableError,
    error_from_response,
)


@pytest.mark.parametrize(
    "status,expected",
    [
        (401, UpCloudAuthError),
        (402, UpCloudPaymentError),
        (403, UpCloudForbiddenError),
        (404, UpCloudNotFoundError),
        (429, UpCloudRateLimitError),
        (500, UpCloudUnavailableError),
        (503, UpCloudUnavailableError),
        (400, UpCloudBadRequestError),
        (409, UpCloudConflictError),
    ],
)
def test_status_http_dipetakan(status: int, expected: type[UpCloudError]) -> None:
    assert isinstance(error_from_response(status, None), expected)


def test_kode_error_auth_dipetakan_walau_status_aneh() -> None:
    error = error_from_response(400, {"error": {"error_code": "TOKEN_EXPIRED"}})
    assert isinstance(error, UpCloudAuthError)


def test_kode_error_state_ilegal_menjadi_conflict() -> None:
    error = error_from_response(400, {"error": {"error_code": "SERVER_STATE_ILLEGAL"}})
    assert isinstance(error, UpCloudConflictError)


def test_kode_error_validasi_menjadi_bad_request() -> None:
    error = error_from_response(400, {"error": {"error_code": "HOSTNAME_INVALID"}})
    assert isinstance(error, UpCloudBadRequestError)


def test_pesan_upcloud_panjang_tidak_diteruskan() -> None:
    panjang = "x" * 500
    error = error_from_response(400, {"error": {"error_code": "INVALID_REQUEST", "error_message": panjang}})
    assert panjang not in (error.detail or "")
    assert error.error_code == "INVALID_REQUEST"


def test_pesan_upcloud_yang_menyebut_token_tidak_diteruskan() -> None:
    error = error_from_response(400, {"error": {"error_message": "The token is invalid", "error_code": "INVALID"}})
    assert "token is invalid" not in (error.detail or "")


def test_pesan_pendek_aman_diteruskan() -> None:
    error = error_from_response(400, {"error": {"error_code": "PLAN_NOT_FOUND", "error_message": "Plan not available"}})
    assert error.detail == "Plan not available"


def test_pesan_ramah_menyebut_solusi() -> None:
    auth = error_from_response(401, None)
    assert ".env" in (auth.detail or "")
    payment = error_from_response(402, None)
    assert "hub.upcloud.com" in (payment.detail or "")
    unavailable = error_from_response(503, None)
    assert "Tidak ada perubahan" in (unavailable.detail or "")


def test_to_dict_tanpa_data_sensitif() -> None:
    error = error_from_response(401, {"error": {"error_code": "AUTHENTICATION_FAILED"}})
    data = error.to_dict()
    assert set(data) <= {"code", "message", "detail"}
    assert "Authorization" not in str(data)
