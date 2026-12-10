"""OWNER-ACTIVATION-001: the CLI's stdin password reader (no database)."""

import io
import sys

import pytest

from app.platform import cli


class _Stdin(io.TextIOWrapper):
    def isatty(self) -> bool:  # pragma: no cover - trivial
        return False


def _stdin(data: bytes) -> io.TextIOWrapper:
    return _Stdin(io.BytesIO(data), encoding="utf-8")


@pytest.mark.parametrize(
    "data",
    [
        b"Synthetic Owner Passphrase 2026\r\n",
        b"Synthetic Owner Passphrase 2026\n",
        b"\xef\xbb\xbfSynthetic Owner Passphrase 2026\r\n",  # Windows PowerShell pipe adds a BOM
    ],
)
def test_password_from_stdin_strips_line_ending_and_bom(monkeypatch, data: bytes) -> None:
    monkeypatch.setattr(sys, "stdin", _stdin(data))
    assert cli._read_password(True) == "Synthetic Owner Passphrase 2026"


def test_empty_stdin_password_refused(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "stdin", _stdin(b"\r\n"))
    assert cli._read_password(True) is None
    assert "empty password" in capsys.readouterr().err


def test_prompt_refused_without_terminal(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "stdin", _stdin(b"x\n"))
    assert cli._read_password(False) is None
    assert "--password-stdin" in capsys.readouterr().err
