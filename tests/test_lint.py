import subprocess
import sys


def test_ruff_lint():
    """Run ruff check on src and tests."""
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "src", "tests"],
        capture_output=True,
        text=True,
    )
    assert (
        result.returncode == 0
    ), f"Ruff lint errors:\n{result.stdout}\n{result.stderr}"


def test_black_format():
    """Run black check on src and tests."""
    result = subprocess.run(
        [sys.executable, "-m", "black", "--check", "src", "tests"],
        capture_output=True,
        text=True,
    )
    assert (
        result.returncode == 0
    ), f"Black format errors:\n{result.stdout}\n{result.stderr}"


def test_mypy_typecheck():
    """Run mypy on src."""
    result = subprocess.run(
        [sys.executable, "-m", "mypy", "src"], capture_output=True, text=True
    )
    assert (
        result.returncode == 0
    ), f"Mypy typecheck errors:\n{result.stdout}\n{result.stderr}"
