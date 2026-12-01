"""唱词对位台 —— Flask 服务端。

单首作品、内存态；工作底谱接口：
  GET  /                对位页（录入 / 对位 / 改谱 / 选调发谱）
  GET  /api/state       当前工作底谱状态
  POST /api/song        录入唱词与两段旋律，生成首次对位
  POST /api/lock        锁定/解锁某个字的起拍
  POST /api/edit        改谱（拆分/合并）并重新对位；排不出则保留原谱原对位
  POST /api/reset       清空工作底谱（不影响已发出的分谱链接）

选调发谱（本轮新增）：
  POST /api/plans       填两部音域 → 枚举可行选调方案，建立“列方案快照”
  POST /api/publish     选方案为某一部发谱；底谱/音域与列方案时不一致则
                        409 要求重新选调且不产生新发谱记录
  GET  /api/publishes   历次发谱摘要（助教页展示新旧链接）
  GET  /api/publications/<pid>   某次发谱的不可变快照（只读页取数）
  GET  /p/<pid>         该次发谱对应声部的音符只读页（链接一）
  GET  /p/<pid>/lyrics  同一次发谱的唱词落拍只读页（链接二）
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
from datetime import datetime, timezone

from flask import Flask, jsonify, render_template, request

import arrange
from arrange import range_from_payload, shift_notes
from core import (
    ParseError,
    initial_alignment,
    merge_notes,
    onset_set,
    parse_melody,
    realign,
    shared_onsets,
    split_note,
    total_grids,
)

app = Flask(__name__)
_lock = threading.Lock()

# 工作底谱：lyrics=[str], voices={"A":[Note], "B":[Note]}, alignment=[int], locked=[bool]
STATE: dict | None = None

# 列方案快照：listing_id -> {id, baseHash, ranges, plans:[dict], createdAt}
LISTINGS: dict[str, dict] = {}

# 已发谱记录（不可变快照）：pid -> publication dict
PUBLICATIONS: dict[str, dict] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _base_fingerprint(state: dict) -> str:
    """底谱指纹：唱词 + 两声部全部音符（音高/时值）。

    对位起拍由底谱与改谱过程决定；锁定本身不改对位，故不入指纹。
    改谱（拆/合）必然改变音符序列，重新录入会改变唱词或旋律。
    """
    payload = {
        "lyrics": list(state["lyrics"]),
        "voices": {
            name: [(n.midi, n.dur) for n in state["voices"][name]]
            for name in ("A", "B")
        },
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _snapshot() -> dict:
    assert STATE is not None
    a, b = STATE["voices"]["A"], STATE["voices"]["B"]
    shared = shared_onsets(a, b)
    return {
        "lyrics": STATE["lyrics"],
        "totalGrids": total_grids(a),
        "voices": {
            name: {
                "notes": [n.to_dict() for n in notes],
                "onsets": sorted(onset_set(notes)),
            }
            for name, notes in STATE["voices"].items()
        },
        "sharedOnsets": shared,
        "alignment": STATE["alignment"],
        "locked": STATE["locked"],
    }


def _err(status: int, message: str):
    return jsonify({"ok": False, "error": message}), status


def _links(pid: str) -> dict[str, str]:
    """每次发谱给出的两个只读链接（相对路径，前端拼 origin 便于复制）。"""
    return {"notes": f"/p/{pid}", "lyrics": f"/p/{pid}/lyrics"}


def _pub_summary(pub: dict) -> dict:
    return {
        "id": pub["id"],
        "createdAt": pub["createdAt"],
        "part": pub["part"],
        "partLabel": pub["parts"][pub["part"]]["label"],
        "plan": pub["plan"],
        "ranges": pub["ranges"],
        "lyricsCount": len(pub["lyrics"]),
        "totalGrids": pub["parts"]["A"]["totalGrids"],
        "links": _links(pub["id"]),
    }


# ---------------------------------------------------------------- 页面

@app.get("/")
def index():
    return render_template("index.html")


@app.get("/p/<pid>")
def part_page(pid: str):
    with _lock:
        pub = PUBLICATIONS.get(pid)
    if pub is None:
        return render_template("missing.html", pid=pid), 404
    return render_template("part.html", pid=pid, part=pub["part"])


@app.get("/p/<pid>/<part_key>")
def part_page_for(pid: str, part_key: str):
    # /p/<pid>/lyrics 由上面的专用路由优先匹配；这里只接受 A/B 声部页
    if part_key not in ("A", "B"):
        return render_template("missing.html", pid=f"{pid}/{part_key}"), 404
    with _lock:
        pub = PUBLICATIONS.get(pid)
    if pub is None:
        return render_template("missing.html", pid=pid), 404
    return render_template("part.html", pid=pid, part=part_key)


@app.get("/p/<pid>/lyrics")
def lyrics_page(pid: str):
    with _lock:
        pub = PUBLICATIONS.get(pid)
    if pub is None:
        return render_template("missing.html", pid=pid), 404
    return render_template("lyrics.html", pid=pid)


# ---------------------------------------------------------------- 工作底谱 API

@app.get("/api/state")
def get_state():
    with _lock:
        if STATE is None:
            return jsonify({"ok": True, "empty": True})
        return jsonify({"ok": True, "empty": False, "state": _snapshot()})


@app.post("/api/song")
def create_song():
    global STATE
    data = request.get_json(force=True)
    lyrics = [ch for ch in (data.get("lyrics") or "") if not ch.isspace()]
    if not lyrics:
        return _err(400, "唱词为空")
    try:
        va = parse_melody(data.get("voiceA") or "")
        vb = parse_melody(data.get("voiceB") or "")
    except ParseError as e:
        return _err(400, str(e))
    if total_grids(va) != total_grids(vb):
        return _err(
            400,
            f"两段旋律须等长：高声部 {total_grids(va)} 格，低声部 {total_grids(vb)} 格",
        )
    shared = shared_onsets(va, vb)
    align = initial_alignment(len(lyrics), shared)
    if align is None:
        return _err(
            400,
            f"共有起拍只有 {len(shared)} 个，少于唱词字数 {len(lyrics)}，无法逐字落拍",
        )
    with _lock:
        STATE = {
            "lyrics": lyrics,
            "voices": {"A": va, "B": vb},
            "alignment": align,
            "locked": [False] * len(lyrics),
        }
        return jsonify({"ok": True, "state": _snapshot()})


@app.post("/api/lock")
def toggle_lock():
    data = request.get_json(force=True)
    with _lock:
        if STATE is None:
            return _err(409, "尚未录入作品")
        idx = data.get("index")
        if not isinstance(idx, int) or not 0 <= idx < len(STATE["lyrics"]):
            return _err(400, "字序号无效")
        STATE["locked"][idx] = bool(data.get("locked"))
        return jsonify({"ok": True, "state": _snapshot()})


@app.post("/api/edit")
def edit():
    data = request.get_json(force=True)
    with _lock:
        if STATE is None:
            return _err(409, "尚未录入作品")
        voice = data.get("voice")
        if voice not in ("A", "B"):
            return _err(400, "声部须为 A（高）或 B（低）")
        op = data.get("op")
        idx = data.get("index")
        if not isinstance(idx, int):
            return _err(400, "音符序号无效")
        notes = STATE["voices"][voice]
        try:
            if op == "split":
                offset = data.get("offset")
                if not isinstance(offset, int):
                    return _err(400, "拆分点（格）须为整数")
                new_notes = split_note(notes, idx, offset)
            elif op == "merge":
                new_notes = merge_notes(notes, idx)
            else:
                return _err(400, "未知操作，须为 split 或 merge")
        except ParseError as e:
            return _err(400, str(e))

        shared = shared_onsets(new_notes, STATE["voices"]["B" if voice == "A" else "A"])
        new_align, reason, moved = realign(
            STATE["lyrics"], STATE["alignment"], STATE["locked"], shared
        )
        if new_align is None:
            # 排不出：两声部原谱与对位一律保留，只回原因
            return _err(409, f"改谱后无法重新对位，已保留原谱与原对位。原因：{reason}")

        STATE["voices"][voice] = new_notes
        STATE["alignment"] = new_align
        return jsonify({"ok": True, "moved": moved, "state": _snapshot()})


@app.post("/api/reset")
def reset():
    global STATE
    with _lock:
        STATE = None
    # 已发出的分谱是团员手中的快照链接，不因助教清空工作台而失效。
    return jsonify({"ok": True})


# ---------------------------------------------------------------- 选调 / 发谱 API

@app.post("/api/plans")
def list_plans():
    """按当前底谱与所填两部音域枚举方案，并建立列方案快照。"""
    data = request.get_json(force=True) or {}
    ranges_payload = data.get("ranges")
    with _lock:
        if STATE is None:
            return _err(409, "尚未录入底谱，请先在第 1 步录入唱词与两段旋律再选调")
        try:
            range_a = range_from_payload(
                ranges_payload.get("A") if isinstance(ranges_payload, dict) else data.get("rangeA"),
                "高声部 A",
            )
            range_b = range_from_payload(
                ranges_payload.get("B") if isinstance(ranges_payload, dict) else data.get("rangeB"),
                "低声部 B",
            )
            plans = arrange.enumerate_plans(
                STATE["voices"]["A"], STATE["voices"]["B"], range_a, range_b
            )
        except ParseError as e:
            return _err(400, str(e))

        listing_id = secrets.token_hex(8)
        listing = {
            "id": listing_id,
            "baseHash": _base_fingerprint(STATE),
            "ranges": {"A": range_a.to_dict(), "B": range_b.to_dict()},
            "plans": [p.to_dict() for p in plans],
            "totalCombos": arrange.TOTAL_COMBOS,
            "createdAt": _now_iso(),
        }
        LISTINGS[listing_id] = listing
        return jsonify(
            {
                "ok": True,
                "listing": {
                    "id": listing_id,
                    "ranges": listing["ranges"],
                    "plans": listing["plans"],
                    "totalCombos": listing["totalCombos"],
                    "createdAt": listing["createdAt"],
                },
            }
        )


@app.post("/api/publish")
def publish():
    """从某次列方案快照中选一个方案，为指定声部发谱。

    发谱前严格核对：当前底谱指纹与提交的音域必须和列方案时一致；
    任一不同则 409 提示重新选调，且本次不写入任何发谱记录。
    """
    data = request.get_json(force=True) or {}
    listing_id = data.get("listingId")
    plan_id = data.get("planId")
    part = data.get("part")
    if part not in ("A", "B"):
        return _err(400, "发谱声部无效：须为 A（高声部）或 B（低声部）")
    if not isinstance(listing_id, str) or not listing_id:
        return _err(400, "缺少选调记录，请先列出可选方案")

    with _lock:
        if STATE is None:
            return _err(409, "底谱已清空，无法发谱；请重新录入底谱并重新选调")
        listing = LISTINGS.get(listing_id)
        if listing is None:
            return _err(409, "选调记录不存在或已失效，请重新「列出可选方案」后再发谱")

        # 1) 核对“所填音域”：以发谱请求里当前表单值为准，与列方案快照比较
        ranges_payload = data.get("ranges")
        try:
            cur_a = range_from_payload(
                ranges_payload.get("A") if isinstance(ranges_payload, dict) else data.get("rangeA"),
                "高声部 A",
            ).to_dict()
            cur_b = range_from_payload(
                ranges_payload.get("B") if isinstance(ranges_payload, dict) else data.get("rangeB"),
                "低声部 B",
            ).to_dict()
        except ParseError as e:
            return _err(400, str(e))
        current_ranges = {"A": cur_a, "B": cur_b}
        if current_ranges != listing["ranges"]:
            return _err(
                409,
                "所填音域与列出方案时不同，请重新选调（重新点击「列出可选方案」）；"
                "本次未发新谱。",
            )

        # 2) 核对“底谱”：当前工作底谱指纹必须与列方案时一致
        if _base_fingerprint(STATE) != listing["baseHash"]:
            return _err(
                409,
                "底谱在列出方案之后已被修改（改谱或重新录入），请重新选调；"
                "本次未发新谱。",
            )

        # 3) 选中的方案必须来自本次列出的方案
        plan = next((p for p in listing["plans"] if p["id"] == plan_id), None)
        if plan is None:
            return _err(400, "所选方案不在本次列出的方案中，请重新选调后选择")

        # 4) 冻结不可变发谱快照（两部移调结果都存下，链接只展示所发部 + 唱词落拍）
        try:
            shifted_a = shift_notes(STATE["voices"]["A"], plan["shiftA"])
            shifted_b = shift_notes(STATE["voices"]["B"], plan["shiftB"])
        except ParseError as e:
            return _err(409, f"方案移调结果非法，未发谱：{e}")

        pid = secrets.token_hex(8)
        pub = {
            "id": pid,
            "seq": len(PUBLICATIONS) + 1,  # 单调序号，保证历次发谱按发谱先后排序
            "createdAt": _now_iso(),
            "part": part,
            "listingId": listing_id,
            "plan": plan,
            "ranges": listing["ranges"],
            "baseHash": listing["baseHash"],
            "lyrics": list(STATE["lyrics"]),
            "alignment": list(STATE["alignment"]),
            "locked": list(STATE["locked"]),
            "parts": {
                "A": {
                    "label": "高声部 A",
                    "totalGrids": total_grids(shifted_a),
                    "notes": [n.to_dict() for n in shifted_a],
                    "onsets": sorted(onset_set(shifted_a)),
                },
                "B": {
                    "label": "低声部 B",
                    "totalGrids": total_grids(shifted_b),
                    "notes": [n.to_dict() for n in shifted_b],
                    "onsets": sorted(onset_set(shifted_b)),
                },
            },
        }
        PUBLICATIONS[pid] = pub
        return jsonify({"ok": True, "publication": _pub_summary(pub)})


@app.get("/api/publishes")
def list_publishes():
    with _lock:
        pubs = sorted(PUBLICATIONS.values(), key=lambda p: p["seq"], reverse=True)
        items = [_pub_summary(pub) for pub in pubs]
    return jsonify({"ok": True, "publishes": items})


@app.get("/api/publications/<pid>")
def get_publication(pid: str):
    with _lock:
        pub = PUBLICATIONS.get(pid)
        if pub is None:
            return _err(404, "发谱链接不存在或服务已重启（内存态链接仅在服务运行期间有效）")
        return jsonify({"ok": True, "publication": pub})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
