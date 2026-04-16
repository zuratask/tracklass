"""Tests for GeoVision count parsing."""
from __future__ import annotations

import pytest

import parse_gv


def test_apply_count_updates_exist_person_count():
    cur: dict = {"entry": 0, "exit": 0, "stay": 0}
    ok, reason = parse_gv.apply_count_updates(
        "<existPersonCount>42</existPersonCount>", cur
    )
    assert ok is True
    assert cur["stay"] == 42
    assert "existPersonCount" in reason


def test_apply_count_updates_enter_leave_exist_together():
    cur: dict = {}
    ok, _ = parse_gv.apply_count_updates(
        "<enterPersonCount>1</enterPersonCount>"
        "<leavePersonCount>2</leavePersonCount>"
        "<existPersonCount>3</existPersonCount>",
        cur,
    )
    assert ok is True
    assert cur["entry"] == 1
    assert cur["exit"] == 2
    assert cur["stay"] == 3


def test_apply_count_updates_entrance_exit_stay_person_shape():
    cur: dict = {}
    body = (
        "<entranceCount foo=1><person>10</person></entranceCount>"
        "<exitCount><person>20</person></exitCount>"
        "<stayCount><person>30</person></stayCount>"
    )
    ok, reason = parse_gv.apply_count_updates(body, cur)
    assert ok is True
    assert cur["entry"] == 10
    assert cur["exit"] == 20
    assert cur["stay"] == 30
    assert "entranceCount" in reason


def test_apply_count_updates_cpc_cross_overwrites_counters():
    cur: dict = {"entry": 1, "exit": 2, "stay": 3}
    ok, _ = parse_gv.apply_count_updates(
        "<crossInNumber>99</crossInNumber><crossOutNumber>88</crossOutNumber>", cur
    )
    assert ok is True
    assert cur["entry"] == 99
    assert cur["exit"] == 88


def test_apply_count_updates_second_shape_wins_same_body():
    """If multiple shapes match, later branches overwrite (matches production order)."""
    cur: dict = {}
    body = (
        "<existPersonCount>1</existPersonCount>"
        "<entranceCount><person>5</person></entranceCount>"
    )
    ok, _ = parse_gv.apply_count_updates(body, cur)
    assert ok is True
    assert cur["entry"] == 5
    assert cur["stay"] == 1


def test_apply_count_updates_no_counters():
    cur: dict = {"entry": 1}
    ok, reason = parse_gv.apply_count_updates("<foo/>", cur)
    assert ok is False
    assert cur["entry"] == 1
    assert "no_counter_fields" in reason


def test_apply_count_updates_smart_only_in_reason():
    cur: dict = {}
    ok, reason = parse_gv.apply_count_updates(
        "<smartType>PeopleCounting</smartType>", cur
    )
    assert ok is False
    assert "smart=PeopleCounting" in reason


@pytest.mark.parametrize(
    "body,expected",
    [
        ("", "?"),
        ("<smartType>  X  </smartType>", "X"),
    ],
)
def test_smart_label(body: str, expected: str):
    assert parse_gv.smart_label(body) == expected
