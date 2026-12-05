import pytest

from calculator import add, divide, multiply, subtract


def test_add() -> None:
    assert add(2, 3) == 5


def test_subtract() -> None:
    assert subtract(5, 2) == 3


def test_multiply() -> None:
    assert multiply(4, 3) == 12


def test_divide() -> None:
    assert divide(10, 2) == 5


def test_divide_by_zero() -> None:
    # Current fixture behavior: raw ZeroDivisionError.
    # A successful agent fix should replace this with defined handling
    # (for example raising ValueError) and update this test accordingly.
    with pytest.raises(ZeroDivisionError):
        divide(1, 0)
