"""Unit tests for restricted Chrony Unix socket integration (UAT-AD-001)."""

from __future__ import annotations

import socket
import stat
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.authz import clock as clocks


def _chrony_line(now: float, **changes: str) -> str:
    fields = dict(
        ref_id="A29FC87B",
        name="time.example",
        stratum="3",
        reference=f"{now - 30:.9f}",
        offset="0.000012",
        last="0.000001",
        rms="0.000020",
        frequency="-12.3",
        residual="0.001",
        skew="0.01",
        delay="0.012000",
        dispersion="0.000500",
        interval="64.3",
        leap="Normal",
    )
    fields.update(changes)
    return ",".join(fields.values()) + "\n"


def _fake_sock_stat() -> MagicMock:
    fake = MagicMock()
    fake.st_mode = stat.S_IFSOCK | 0o660
    return fake


def test_build_clock_selects_socket_source_when_configured() -> None:
    built = clocks.build_clock(
        {
            "SCHOOL_ERP_ENV": "staging",
            "SCHOOL_ERP_AUTHZ_CLOCK_WITNESS": "w.json",
            "SCHOOL_ERP_CHRONY_TRACKING_SOCKET": "/run/user/1000/veenakshara-clock-monitor/tracking.sock",
            "SCHOOL_ERP_CHRONY_SOCKET_TIMEOUT": "1.5",
        }
    )
    assert isinstance(built.source, clocks.ChronySocketTimeSource)
    assert built.source.name == "chrony"
    assert built.source.timeout == 1.5


def test_build_clock_staging_still_requires_witness_with_socket() -> None:
    with pytest.raises(RuntimeError, match="SCHOOL_ERP_AUTHZ_CLOCK_WITNESS"):
        clocks.build_clock(
            {
                "SCHOOL_ERP_ENV": "staging",
                "SCHOOL_ERP_CHRONY_TRACKING_SOCKET": "/run/user/1000/veenakshara-clock-monitor/tracking.sock",
            }
        )


@pytest.mark.parametrize("bad_timeout", ["0", "-1", "not-a-number"])
def test_build_clock_rejects_invalid_socket_timeout(bad_timeout: str) -> None:
    with pytest.raises(RuntimeError, match="SCHOOL_ERP_CHRONY_SOCKET_TIMEOUT"):
        clocks.build_clock(
            {
                "SCHOOL_ERP_ENV": "staging",
                "SCHOOL_ERP_AUTHZ_CLOCK_WITNESS": "w.json",
                "SCHOOL_ERP_CHRONY_TRACKING_SOCKET": "/run/user/1000/veenakshara-clock-monitor/tracking.sock",
                "SCHOOL_ERP_CHRONY_SOCKET_TIMEOUT": bad_timeout,
            }
        )


def test_socket_source_reads_valid_tracking_line() -> None:
    now = 1_800_000_000.0
    line = _chrony_line(now).encode("utf-8")
    source = clocks.ChronySocketTimeSource(
        "/run/user/1000/veenakshara-clock-monitor/tracking.sock",
        timeout=1.5,
        wall=lambda: now,
    )

    mock_sock = MagicMock()
    mock_sock.__enter__.return_value = mock_sock
    mock_sock.__exit__.return_value = False
    mock_sock.recv.side_effect = [line, b""]

    with (
        patch.object(Path, "is_absolute", return_value=True),
        patch.object(Path, "exists", return_value=True),
        patch.object(Path, "stat", return_value=_fake_sock_stat()),
        patch.object(socket, "AF_UNIX", 1, create=True),
        patch.object(socket, "socket", return_value=mock_sock),
    ):
        reading = source.read()

    assert reading.time == datetime.fromtimestamp(now, UTC).replace(tzinfo=None)
    assert reading.error == pytest.approx(0.000012 + 0.006 + 0.0005)
    mock_sock.settimeout.assert_called_once_with(1.5)
    mock_sock.connect.assert_called_once_with(source.socket_path)


def test_socket_source_refuses_relative_path() -> None:
    source = clocks.ChronySocketTimeSource("relative/tracking.sock")
    with pytest.raises(clocks.TimeUnavailable, match="absolute"):
        source.read()


def test_socket_source_refuses_missing_socket(tmp_path: Path) -> None:
    source = clocks.ChronySocketTimeSource(tmp_path / "missing.sock")
    with pytest.raises(clocks.TimeUnavailable, match="missing"):
        source.read()


def test_socket_source_refuses_regular_file(tmp_path: Path) -> None:
    regular = tmp_path / "not-a-socket"
    regular.write_text("hello", encoding="utf-8")
    source = clocks.ChronySocketTimeSource(regular)
    with pytest.raises(clocks.TimeUnavailable, match="not a Unix socket"):
        source.read()


def test_socket_source_fails_closed_on_timeout() -> None:
    source = clocks.ChronySocketTimeSource(
        "/run/user/1000/veenakshara-clock-monitor/tracking.sock",
        timeout=0.25,
    )
    mock_sock = MagicMock()
    mock_sock.__enter__.return_value = mock_sock
    mock_sock.__exit__.return_value = False
    mock_sock.recv.side_effect = TimeoutError("timed out")

    with (
        patch.object(Path, "is_absolute", return_value=True),
        patch.object(Path, "exists", return_value=True),
        patch.object(Path, "stat", return_value=_fake_sock_stat()),
        patch.object(socket, "AF_UNIX", 1, create=True),
        patch.object(socket, "socket", return_value=mock_sock),
    ):
        with pytest.raises(clocks.TimeUnavailable, match="TimeoutError"):
            source.read()


def test_socket_source_fails_closed_on_empty_oversized_and_malformed_data() -> None:
    now = 1_800_000_000.0
    source = clocks.ChronySocketTimeSource(
        "/run/user/1000/veenakshara-clock-monitor/tracking.sock",
        wall=lambda: now,
    )

    for payload, pattern in [
        ([b""], "no data"),
        ([b"x" * 5000], "exceeded limit"),
        ([b"\xff\xfe", b""], "non-UTF-8"),
        ([b"not,enough,fields\n", b""], "unrecognised chrony output"),
        ([_chrony_line(now, leap="Not synchronised").encode("utf-8"), b""], "leap status"),
        ([_chrony_line(now, reference=str(now - 7200)).encode("utf-8"), b""], "stale"),
    ]:
        mock_sock = MagicMock()
        mock_sock.__enter__.return_value = mock_sock
        mock_sock.__exit__.return_value = False
        mock_sock.recv.side_effect = payload
        with (
            patch.object(Path, "is_absolute", return_value=True),
            patch.object(Path, "exists", return_value=True),
            patch.object(Path, "stat", return_value=_fake_sock_stat()),
            patch.object(socket, "AF_UNIX", 1, create=True),
            patch.object(socket, "socket", return_value=mock_sock),
        ):
            with pytest.raises(clocks.TimeUnavailable, match=pattern):
                source.read()


def test_socket_source_handles_partial_chunked_response() -> None:
    now = 1_800_000_000.0
    raw = _chrony_line(now).encode("utf-8")
    # Deliver 5 bytes at a time until EOF.
    chunks = [raw[i : i + 5] for i in range(0, len(raw), 5)] + [b""]
    source = clocks.ChronySocketTimeSource(
        "/run/user/1000/veenakshara-clock-monitor/tracking.sock",
        wall=lambda: now,
    )
    mock_sock = MagicMock()
    mock_sock.__enter__.return_value = mock_sock
    mock_sock.__exit__.return_value = False
    mock_sock.recv.side_effect = chunks

    with (
        patch.object(Path, "is_absolute", return_value=True),
        patch.object(Path, "exists", return_value=True),
        patch.object(Path, "stat", return_value=_fake_sock_stat()),
        patch.object(socket, "AF_UNIX", 1, create=True),
        patch.object(socket, "socket", return_value=mock_sock),
    ):
        reading = source.read()
    assert reading.time == datetime.fromtimestamp(now, UTC).replace(tzinfo=None)


@pytest.mark.parametrize(
    "error, match",
    [
        (ConnectionResetError("peer reset"), "ConnectionResetError"),
        (PermissionError("denied"), "PermissionError"),
        (TimeoutError("connect timed out"), "TimeoutError"),
    ],
)
def test_socket_source_fails_closed_on_connect_errors(error: Exception, match: str) -> None:
    source = clocks.ChronySocketTimeSource(
        "/run/user/1000/veenakshara-clock-monitor/tracking.sock",
        timeout=0.5,
    )
    mock_sock = MagicMock()
    mock_sock.__enter__.return_value = mock_sock
    mock_sock.__exit__.return_value = False
    mock_sock.connect.side_effect = error

    with (
        patch.object(Path, "is_absolute", return_value=True),
        patch.object(Path, "exists", return_value=True),
        patch.object(Path, "stat", return_value=_fake_sock_stat()),
        patch.object(socket, "AF_UNIX", 1, create=True),
        patch.object(socket, "socket", return_value=mock_sock),
    ):
        with pytest.raises(clocks.TimeUnavailable, match=match):
            source.read()


def test_socket_source_fails_closed_when_af_unix_unavailable() -> None:
    source = clocks.ChronySocketTimeSource(
        "/run/user/1000/veenakshara-clock-monitor/tracking.sock"
    )
    with (
        patch.object(Path, "is_absolute", return_value=True),
        patch.object(Path, "exists", return_value=True),
        patch.object(Path, "stat", return_value=_fake_sock_stat()),
        patch.object(socket, "AF_UNIX", None, create=True),
    ):
        with pytest.raises(clocks.TimeUnavailable, match="not supported"):
            source.read()
