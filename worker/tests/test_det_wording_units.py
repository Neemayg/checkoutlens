"""Wording rules added in detector 2.2.0. The positives are phrased for these tests after the
kinds of text seen in the open half of the external set; the negatives are the ordinary choices
the wider rules must not catch."""

import pytest

from checkoutlens_detect.confirm_shaming import SHAME_RE, _plain
from checkoutlens_extract.timers import parse_timer


@pytest.mark.parametrize("t", [
    "No thanks, I don’t want to save money", "I don´t want a discount",
    "No, I'd rather pay full price", "No thanks, I'll just pay the regular price",
    "I hate great deals", "No thanks, I don't like free stuff", "No, I don't feel lucky",
    "I'd rather not save", "I'll check out without a discount", "I don't mind missing out",
    "No thanks, I don't want 15% off my first order", "I prefer paying more", "I'll risk it"])
def test_wording_that_puts_the_shopper_down(t: str) -> None:
    assert SHAME_RE.search(_plain(t)), t


@pytest.mark.parametrize("t", [
    "No thanks", "Not now", "No thanks, I'm not interested", "Continue without protection",
    "I don't want to save my card", "I don't want to save this address for later",
    "I don't want to save payment details", "I don't want offers by email",
    "I don't want deals on WhatsApp", "I do not want offers via SMS",
    "I don't need a free gift wrap", "I don't want a free gift message",
    "I'll pay the full amount now", "I'd rather pay in full", "I'd rather pay on delivery",
    "I prefer to pay by UPI", "I want to pay extra attention to size",
    "I don't have a coupon", "I'll continue without an account", "I prefer standard delivery",
    "No, I don't want insurance", "I'd rather choose myself", "I would like to remove this item",
    "I don't need a carry bag", "I don't care for a receipt", "I'd rather not save this card"])
def test_ordinary_choices_are_not_shaming(t: str) -> None:
    assert not SHAME_RE.search(_plain(t)), t


@pytest.mark.parametrize("t,secs", [
    ("Your cart is reserved for 09:35 minutes!", 575), ("Items reserved for 15:00", 900),
    ("00 Days 02 Hrs 26 Mins 12 Sec", 8772), ("00Days17Hours12Mins13Secs", 61933),
    ("2 DAYS 13:06:13", 219973), ("1day21:04:58", 162298), ("SALE 07:25:41", 26741),
    ("LIMITED TIME 00 : 46 : 11", 2771), ("Released in 29 minutes :07 seconds", 1747)])
def test_countdowns_as_shops_write_them(t: str, secs: int) -> None:
    r = parse_timer(t, t)
    assert r and r.remaining_s == secs, (t, r)


def test_flip_timer_digits_are_unreadable_not_misread() -> None:
    r = parse_timer("0011Days:0088Hours:4411Minutes", "0011Days:0088Hours:4411Minutes")
    assert r and r.remaining_s is None and r.urgency_wording


@pytest.mark.parametrize("t", [
    "Order placed 2026-12-23 10:05:22", "Updated 23/12/2026 10:05:22", "23 Dec 2026, 10:05:22",
    "Your delivery slot is reserved for 10:00", "Table reserved for 19:30",
    "Delivery within 10:00 - 14:00", "Order between 09:00 to 21:00", "Video 01:12:30 length",
    "Delivery in 2 days 4 hours", "Order within 2 hours for delivery tomorrow",
    "Warranty 2 years 6 months", "Pack of 3 m cable", "Total 12:30:45 duration",
    "Last updated 10:05:22", "Open 9:00-21:00"])
def test_times_estimates_and_stamps_are_not_countdowns(t: str) -> None:
    r = parse_timer(t, t)
    assert r is None or r.remaining_s is None, (t, r)
