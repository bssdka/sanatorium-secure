"""Модульные тесты валидации схем бронирования."""

import pytest
from pydantic import ValidationError

from app.schemas.booking import BookingCreate


def test_booking_dates_ok():
    booking = BookingCreate(room_id=1, check_in="2027-01-10", check_out="2027-01-12")
    assert (booking.check_out - booking.check_in).days == 2


def test_booking_dates_invalid():
    with pytest.raises(ValidationError):
        BookingCreate(room_id=1, check_in="2027-01-12", check_out="2027-01-10")
    with pytest.raises(ValidationError):
        BookingCreate(room_id=1, check_in="2027-01-10", check_out="2027-01-10")


def test_booking_too_long():
    with pytest.raises(ValidationError):
        BookingCreate(room_id=1, check_in="2027-01-01", check_out="2027-06-01")


def test_adults_limits():
    with pytest.raises(ValidationError):
        BookingCreate(room_id=1, check_in="2027-01-10", check_out="2027-01-12", adults=0)
