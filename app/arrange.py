"""选调方案枚举与校验（纯函数，不依赖 Flask）。

任务规则：
1. 两部一起升降，共同半音数 ``common`` ∈ [-6, 6]（至多 6 个半音）；
2. 各部还可单独升/降一个八度：``oct_a`` / ``oct_b`` ∈ {-1, 0, +1}（单位 12 半音）；
3. 移调后每个音都必须落在本部填写的最低~最高音域内（含端点）；
4. 逐格（每半拍一格）比较两声部实际发声的音高：移调后
   ``sign(A'_g - B'_g)`` 必须与原谱 ``sign(A_g - B_g)`` 完全一致，
   即每一格两部音高“谁高、谁低、还是相等”的关系与原谱相同。

一个方案对 A/B 两部的有效移位分别为
``shift_a = common + 12*oct_a``、``shift_b = common + 12*oct_b``。
不同参数组合可能得到相同的有效移位（例如 (common=+6, 两部不翻八度)
与 (common=-6, 两部同升一个八度) 的结果谱完全相同），因此按
``(shift_a, shift_b)`` 去重，每组保留移动代价最小、参数最自然的表示。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core import Note, ParseError, canonical_name, parse_pitch

MAX_COMMON_SEMITONES = 6
OCTAVE_CHOICES: tuple[int, ...] = (-1, 0, 1)
# 参数组合总数：13 个共同半音 × 3 × 3 个八度选择 = 117。
TOTAL_COMBOS = (2 * MAX_COMMON_SEMITONES + 1) * len(OCTAVE_CHOICES) ** 2


def cmp_sign(x: int) -> int:
    """整数比较的三态符号：-1 / 0 / +1。"""
    return (x > 0) - (x < 0)


def fmt_shift(s: int) -> str:
    """移位的带符号展示，如 +2 / -10 / 0。"""
    if s > 0:
        return f"+{s}"
    return str(s)


# ---------------------------------------------------------------- 音域

@dataclass(frozen=True)
class VocalRange:
    """一个声部可唱音域，MIDI 音高闭区间 [low, high]。"""

    low: int
    high: int

    @classmethod
    def parse(cls, low: Any, high: Any, label: str) -> "VocalRange":
        if low is None or high is None or (
            isinstance(low, str) and not low.strip()
        ) or (isinstance(high, str) and not high.strip()):
            raise ParseError(f"请填写{label}的最低音和最高音（如 C4、G3 或 MIDI 整数）")
        try:
            low_midi, low_name = parse_pitch(str(low).strip())
            high_midi, high_name = parse_pitch(str(high).strip())
        except ParseError:
            raise
        if low_midi > high_midi:
            raise ParseError(f"{label}音域无效：最低音 {low_name} 高于最高音 {high_name}")
        return cls(low_midi, high_midi)

    def contains_midi(self, midi: int) -> bool:
        return self.low <= midi <= self.high

    def to_dict(self) -> dict[str, Any]:
        return {
            "low": self.low,
            "high": self.high,
            "lowName": canonical_name(self.low),
            "highName": canonical_name(self.high),
        }


def range_from_payload(obj: Any, label: str) -> VocalRange:
    """从请求 JSON 的 ``{low, high}``（或 ``{lowMidi, highMidi}``）构造音域。"""
    if not isinstance(obj, dict):
        raise ParseError(f"缺少{label}的音域填写")
    low = obj.get("low", obj.get("lowMidi"))
    high = obj.get("high", obj.get("highMidi"))
    return VocalRange.parse(low, high, label)


# ---------------------------------------------------------------- 谱面变换

def sounding_pitches(notes: list[Note]) -> list[int]:
    """每格一个发声音高：每个音符按其时值铺满它占有的全部格。"""
    out: list[int] = []
    for n in notes:
        out.extend([n.midi] * n.dur)
    return out


def shifted_midis(notes: list[Note], semitones: int) -> list[int]:
    return [n.midi + semitones for n in notes]


def shift_notes(notes: list[Note], semitones: int) -> list[Note]:
    """把整声部所有音符平移若干半音，时值与序号不变。"""
    out: list[Note] = []
    for n in notes:
        midi = n.midi + semitones
        if not 0 <= midi <= 127:
            raise ParseError(f"移调后音高 {canonical_name(midi)} 超出 MIDI 范围")
        out.append(Note(midi, canonical_name(midi), n.dur))
    return out


def relations_preserved(
    pa: list[int], pb: list[int], shift_a: int, shift_b: int
) -> bool:
    """逐格核对移调后 A/B 音高的三态关系是否与原谱一致。"""
    if len(pa) != len(pb):
        return False
    for a, b in zip(pa, pb):
        if cmp_sign(a + shift_a - (b + shift_b)) != cmp_sign(a - b):
            return False
    return True


def octave_word(octave: int) -> str:
    return {1: "升一个八度", -1: "降一个八度", 0: "不翻八度"}[octave]


def common_shift_word(common: int) -> str:
    if common > 0:
        return f"两部共同升高 {common} 个半音"
    if common < 0:
        return f"两部共同降低 {-common} 个半音"
    return "两部共同移调为 0（不升不降）"


def make_label(common: int, oct_a: int, oct_b: int, shift_a: int, shift_b: int) -> str:
    return (
        f"{common_shift_word(common)}；高声部 {octave_word(oct_a)}"
        f"（有效移位 {fmt_shift(shift_a)}）；低声部 {octave_word(oct_b)}"
        f"（有效移位 {fmt_shift(shift_b)}）"
    )


# ---------------------------------------------------------------- 方案

@dataclass
class Plan:
    id: int
    common_shift: int
    oct_a: int
    oct_b: int
    shift_a: int
    shift_b: int
    min_a: int
    max_a: int
    min_b: int
    max_b: int
    label: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "commonShift": self.common_shift,
            "octA": self.oct_a,
            "octB": self.oct_b,
            "shiftA": self.shift_a,
            "shiftB": self.shift_b,
            "label": self.label,
            "resultRangeA": {
                "low": self.min_a,
                "high": self.max_a,
                "lowName": canonical_name(self.min_a),
                "highName": canonical_name(self.max_a),
            },
            "resultRangeB": {
                "low": self.min_b,
                "high": self.max_b,
                "lowName": canonical_name(self.min_b),
                "highName": canonical_name(self.max_b),
            },
        }


def enumerate_plans(
    voice_a: list[Note],
    voice_b: list[Note],
    range_a: VocalRange,
    range_b: VocalRange,
    max_common: int = MAX_COMMON_SEMITONES,
) -> list[Plan]:
    """枚举全部可行方案，按“改动越小越靠前”排序并赋予稳定 id（0 起）。"""
    pa = sounding_pitches(voice_a)
    pb = sounding_pitches(voice_b)
    if len(pa) != len(pb):
        raise ParseError(
            f"两声部总格数不等（高声部 {len(pa)} 格，低声部 {len(pb)} 格），"
            "无法逐格核对高低关系"
        )

    # key=(shift_a, shift_b) -> (优选 rank, (common, oct_a, oct_b))
    best: dict[tuple[int, int], tuple[tuple[int, int], tuple[int, int, int]]] = {}
    for common in range(-max_common, max_common + 1):
        for oct_a in OCTAVE_CHOICES:
            for oct_b in OCTAVE_CHOICES:
                shift_a = common + 12 * oct_a
                shift_b = common + 12 * oct_b
                ma = shifted_midis(voice_a, shift_a)
                mb = shifted_midis(voice_b, shift_b)
                # 音域硬约束（含 MIDI 合法范围；音域本身在 0..127 内）
                if not all(0 <= m <= 127 and range_a.contains_midi(m) for m in ma):
                    continue
                if not all(0 <= m <= 127 and range_b.contains_midi(m) for m in mb):
                    continue
                # 每格高低/相等关系硬约束
                if not relations_preserved(pa, pb, shift_a, shift_b):
                    continue
                # 同一有效移位的多种参数表示：优先少翻八度、其次共同移位绝对值小
                rank = (abs(oct_a) + abs(oct_b), abs(common))
                key = (shift_a, shift_b)
                if key not in best or rank < best[key][0]:
                    best[key] = (rank, (common, oct_a, oct_b))

    ordered = sorted(
        best.items(),
        key=lambda kv: (
            abs(kv[1][1][0]),          # |common|
            abs(kv[1][1][1]) + abs(kv[1][1][2]),  # 翻八度总数
            kv[1][1][0],               # 同序时确定解
            kv[1][1][1],
            kv[1][1][2],
            kv[0][0],
            kv[0][1],
        ),
    )

    plans: list[Plan] = []
    for plan_id, ((shift_a, shift_b), (_, (common, oct_a, oct_b))) in enumerate(ordered):
        ma = shifted_midis(voice_a, shift_a)
        mb = shifted_midis(voice_b, shift_b)
        plans.append(
            Plan(
                id=plan_id,
                common_shift=common,
                oct_a=oct_a,
                oct_b=oct_b,
                shift_a=shift_a,
                shift_b=shift_b,
                min_a=min(ma),
                max_a=max(ma),
                min_b=min(mb),
                max_b=max(mb),
                label=make_label(common, oct_a, oct_b, shift_a, shift_b),
            )
        )
    return plans
