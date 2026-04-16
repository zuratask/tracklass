"""GeoVision alarm body parsing: people-count XML fragments."""
from __future__ import annotations

import re

RE_ENTER_P = re.compile(r"<enterPersonCount[^>]*>(\d+)</enterPersonCount>", re.I)
RE_LEAVE_P = re.compile(r"<leavePersonCount[^>]*>(\d+)</leavePersonCount>", re.I)
RE_EXIST_P = re.compile(r"<existPersonCount[^>]*>(\d+)</existPersonCount>", re.I)

RE_ENTRANCE_PERSON = re.compile(
    r"<entranceCount[^>]*>\s*<person[^>]*>(\d+)</person>", re.I | re.S
)
RE_EXIT_PERSON = re.compile(
    r"<exitCount[^>]*>\s*<person[^>]*>(\d+)</person>", re.I | re.S
)
RE_STAY_PERSON = re.compile(
    r"<stayCount[^>]*>\s*<person[^>]*>(\d+)</person>", re.I | re.S
)

RE_CROSS_IN = re.compile(r"<crossInNumber[^>]*>(\d+)</crossInNumber>", re.I)
RE_CROSS_OUT = re.compile(r"<crossOutNumber[^>]*>(\d+)</crossOutNumber>", re.I)

RE_SMART = re.compile(r"<smartType[^>]*>([^<]+)</smartType>", re.I)


def smart_label(body: str) -> str:
    sm = RE_SMART.search(body)
    return sm.group(1).strip() if sm else "?"


def apply_count_updates(body: str, cur: dict) -> tuple[bool, str]:
    """
    Try several GeoVision XML shapes; update cur entry/exit/stay when matched.
    Returns (updated_any_counter, reason) — same strings as historical app.py.
    """
    updated = False
    reasons: list[str] = []

    m_e = RE_ENTER_P.search(body)
    m_l = RE_LEAVE_P.search(body)
    m_x = RE_EXIST_P.search(body)
    if m_e or m_l or m_x:
        if m_e:
            cur["entry"] = int(m_e.group(1))
        if m_l:
            cur["exit"] = int(m_l.group(1))
        if m_x:
            cur["stay"] = int(m_x.group(1))
        updated = True
        reasons.append("enterPersonCount/leavePersonCount/existPersonCount")

    m1 = RE_ENTRANCE_PERSON.search(body)
    m2 = RE_EXIT_PERSON.search(body)
    m3 = RE_STAY_PERSON.search(body)
    if m1 or m2 or m3:
        if m1:
            cur["entry"] = int(m1.group(1))
        if m2:
            cur["exit"] = int(m2.group(1))
        if m3:
            cur["stay"] = int(m3.group(1))
        updated = True
        reasons.append("entranceCount/exitCount/stayCount person")

    ci = RE_CROSS_IN.search(body)
    co = RE_CROSS_OUT.search(body)
    if ci or co:
        if ci:
            cur["entry"] = int(ci.group(1))
        if co:
            cur["exit"] = int(co.group(1))
        updated = True
        reasons.append("crossInNumber/crossOutNumber (CPC)")

    sm = RE_SMART.search(body)
    smart = sm.group(1).strip() if sm else None

    if updated:
        return True, "+".join(reasons) + (f" smart={smart}" if smart else "")

    return False, (f"no_counter_fields smart={smart}" if smart else "no_counter_fields")
