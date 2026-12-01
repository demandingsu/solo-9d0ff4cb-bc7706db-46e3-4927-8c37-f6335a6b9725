"""选调方案核心自测：音域解析、枚举约束（共同±6、各部±八度、音域、逐格关系）、去重与确定性。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from arrange import (
    TOTAL_COMBOS,
    VocalRange,
    enumerate_plans,
    range_from_payload,
    relations_preserved,
    sounding_pitches,
    shift_notes,
)
from core import ParseError, parse_melody


def mel(text):
    return parse_melody(text)


DEMO_A = "C4:2 D4:2 E4:2 C4:2 G4:2 A4:2 E4:2 G4:2"
DEMO_B = "C3:2 C3:2 E3:2 G3:2 C3:4 G3:4"
WIDE_A = VocalRange.parse("G3", "C6", "A")
WIDE_B = VocalRange.parse("C2", "G4", "B")


def independent_check(voice_a, voice_b, ra, rb, plan):
    """按题述规则独立复核一个方案。"""
    assert -6 <= plan["commonShift"] <= 6
    assert plan["octA"] in (-1, 0, 1) and plan["octB"] in (-1, 0, 1)
    assert plan["shiftA"] == plan["commonShift"] + 12 * plan["octA"]
    assert plan["shiftB"] == plan["commonShift"] + 12 * plan["octB"]

    ta = shift_notes(voice_a, plan["shiftA"])
    tb = shift_notes(voice_b, plan["shiftB"])
    assert all(ra.contains_midi(n.midi) for n in ta)
    assert all(rb.contains_midi(n.midi) for n in tb)

    pa, pb = sounding_pitches(voice_a), sounding_pitches(voice_b)
    assert relations_preserved(pa, pb, plan["shiftA"], plan["shiftB"])


def test_range_parsing_and_validation():
    r = VocalRange.parse("C4", "G5", "高声部 A")
    assert (r.low, r.high) == (60, 79)
    r2 = VocalRange.parse(55, 84, "A")  # JSON 数字经 str 也可解析
    assert (r2.low, r2.high) == (55, 84)
    with pytest.raises(ParseError, match="高于最高音"):
        VocalRange.parse("C5", "C4", "A")
    with pytest.raises(ParseError, match="最低音和最高音"):
        VocalRange.parse("", "C4", "A")
    with pytest.raises(ParseError):
        range_from_payload({"low": "H4", "high": "C6"}, "A")
    with pytest.raises(ParseError):
        range_from_payload(None, "A")


def test_total_combo_space_is_117():
    assert TOTAL_COMBOS == 13 * 9


def test_demo_enumeration_all_plans_valid_and_unique():
    a, b = mel(DEMO_A), mel(DEMO_B)
    plans = enumerate_plans(a, b, WIDE_A, WIDE_B)
    assert len(plans) >= 10
    keys = set()
    for p in plans:
        d = p.to_dict()
        independent_check(a, b, WIDE_A, WIDE_B, d)
        key = (d["shiftA"], d["shiftB"])
        assert key not in keys, f"有效移位重复: {key}"
        keys.add(key)
    # 恒等方案（不移调、不翻八度）在宽音域下必然可行且排在最前
    assert (plans[0].common_shift, plans[0].oct_a, plans[0].oct_b) == (0, 0, 0)
    assert plans[0].shift_a == 0 and plans[0].shift_b == 0


def test_relation_constraint_blocks_crossing_octave_flip():
    # 原谱每格 A 只比 B 高 1 个半音（C4 vs B3），关系为 A>B
    a = mel("C4:2")
    b = mel("B3:2")
    wide = VocalRange.parse("C2", "C7", "x")  # 宽到移除音域过滤，只看关系
    plans = enumerate_plans(a, b, wide, wide)
    eff = {(p.shift_a, p.shift_b): p for p in plans}
    # (s=0, A 不翻, B 升八度) → A'=60, B'=59+12=71，关系翻转为 A<B，必须排除
    assert (0, 12) not in eff
    # (s=0, A 升八度, B 不翻) → 差 13，仍是 A>B，必须保留
    assert (12, 0) in eff
    # 两部同升八度（有效移位相同）关系不变，保留
    assert (12, 12) in eff
    for p in plans:
        independent_check(a, b, wide, wide, p.to_dict())


def test_exact_ranges_leave_only_identity_effective_shift():
    # 音域恰好等于原谱各自音域：任何非零有效移位都会让某个音越界
    a = mel("C4:2 E4:2")     # 60..64
    b = mel("C3:2 G3:2")     # 48..55
    ra = VocalRange.parse("C4", "E4", "A")
    rb = VocalRange.parse("C3", "G3", "B")
    plans = enumerate_plans(a, b, ra, rb)
    assert [(p.common_shift, p.oct_a, p.oct_b) for p in plans] == [(0, 0, 0)]
    assert plans[0].to_dict()["resultRangeA"]["lowName"] == "C4"


def test_range_constraint_forces_upward_shift():
    # A 音域下限就是原谱最低音 C4：A 的有效移位不能为负
    a = mel("C4:2 G4:2")     # 60..67
    b = mel("C3:2 G3:2")     # 48..55
    ra = VocalRange.parse("C4", "C6", "A")  # 60..84 → shift_a ∈ [0,17]
    rb = VocalRange.parse("C2", "G4", "B")  # 36..67
    plans = enumerate_plans(a, b, ra, rb)
    assert plans
    for p in plans:
        assert p.shift_a >= 0
        independent_check(a, b, ra, rb, p.to_dict())


def test_enumeration_is_deterministic():
    a, b = mel(DEMO_A), mel(DEMO_B)
    first = [p.to_dict() for p in enumerate_plans(a, b, WIDE_A, WIDE_B)]
    second = [p.to_dict() for p in enumerate_plans(a, b, WIDE_A, WIDE_B)]
    assert first == second


def test_unequal_lengths_raise():
    with pytest.raises(ParseError, match="总格数不等"):
        enumerate_plans(mel("C4:2"), mel("C3:4"), WIDE_A, WIDE_B)


def test_relation_helper_basic():
    assert relations_preserved([60, 60], [48, 48], 0, 0)
    assert relations_preserved([60, 60], [48, 48], 12, 0)     # 差更大，方向不变
    assert not relations_preserved([60], [59], 0, 12)           # 高低翻转
    assert relations_preserved([60], [60], 0, 0)                # 相等保持
    assert not relations_preserved([60], [60], 0, 12)            # 相等被打破
