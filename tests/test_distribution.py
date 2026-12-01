"""选调发谱接口自测：列方案快照、发谱两链接、陈旧底谱/音域拦截、
不可变快照与新旧链接共存、只读页面与 404。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import server


@pytest.fixture()
def client():
    server.STATE = None
    server.LISTINGS.clear()
    server.PUBLICATIONS.clear()
    server.app.config["TESTING"] = True
    with server.app.test_client() as c:
        yield c


WIDE_RANGES = {
    "A": {"low": "G3", "high": "C6"},
    "B": {"low": "C2", "high": "G4"},
}


def create_song(client, **kw):
    payload = {
        "lyrics": "你好",
        "voiceA": "C4:2 C4:2 E4:4",
        "voiceB": "C3:2 G3:2 C3:4",
    }
    payload.update(kw)
    return client.post("/api/song", json=payload)


def list_plans(client, ranges=None):
    return client.post("/api/plans", json={"ranges": ranges or WIDE_RANGES})


def publish(client, listing_id, plan_id, part="A", ranges=None):
    return client.post(
        "/api/publish",
        json={
            "listingId": listing_id,
            "planId": plan_id,
            "part": part,
            "ranges": ranges or WIDE_RANGES,
        },
    )


def identity_plan(listing):
    return next(p for p in listing["plans"]
                if p["commonShift"] == 0 and p["octA"] == 0 and p["octB"] == 0)


# ---------------------------------------------------------------- 列方案

def test_plans_requires_song(client):
    r = list_plans(client)
    assert r.status_code == 409 and "尚未录入底谱" in r.get_json()["error"]


def test_plans_returns_listing_with_valid_plans(client):
    assert create_song(client).status_code == 200
    r = list_plans(client)
    assert r.status_code == 200, r.get_data(as_text=True)
    listing = r.get_json()["listing"]
    assert listing["totalCombos"] == 117
    assert listing["plans"], "宽音域下应有可行方案"
    ids = [p["id"] for p in listing["plans"]]
    assert ids == list(range(len(ids)))  # 稳定连续 id
    p0 = listing["plans"][0]
    for field in ("commonShift", "octA", "octB", "shiftA", "shiftB", "label",
                  "resultRangeA", "resultRangeB"):
        assert field in p0
    assert identity_plan(listing)["id"] == 0  # 恒等方案排第一


def test_plans_rejects_bad_range(client):
    create_song(client)
    r = list_plans(client, ranges={"A": {"low": "C6", "high": "G3"},
                                   "B": WIDE_RANGES["B"]})
    assert r.status_code == 400 and "高于最高音" in r.get_json()["error"]


# ---------------------------------------------------------------- 发谱

def test_publish_returns_two_links_and_frozen_snapshot(client):
    create_song(client)
    listing = list_plans(client).get_json()["listing"]
    plan = identity_plan(listing)
    r = publish(client, listing["id"], plan["id"], part="A")
    assert r.status_code == 200, r.get_data(as_text=True)
    pub = r.get_json()["publication"]
    pid = pub["id"]

    # 每次发谱正好给出两个只读链接：该部音符 + 同一次发谱的唱词落拍
    assert pub["links"] == {"notes": f"/p/{pid}", "lyrics": f"/p/{pid}/lyrics"}
    assert pub["part"] == "A" and pub["partLabel"] == "高声部 A"
    assert pub["lyricsCount"] == 2

    # 快照 JSON：A 部为原谱（恒等方案），唱词落拍为首次对位 [0,2]
    g = client.get(f"/api/publications/{pid}")
    assert g.status_code == 200
    snap = g.get_json()["publication"]
    assert [n["pitch"] for n in snap["parts"]["A"]["notes"]] == ["C4", "C4", "E4"]
    assert [n["dur"] for n in snap["parts"]["A"]["notes"]] == [2, 2, 4]
    assert snap["lyrics"] == ["你", "好"]
    assert snap["alignment"] == [0, 2]
    # B 部快照也在同一次发谱里
    assert [n["pitch"] for n in snap["parts"]["B"]["notes"]] == ["C3", "G3", "C3"]

    # 两个只读页面均可打开（HTML 外壳；数据由 share.js 取快照渲染）
    assert client.get(f"/p/{pid}").status_code == 200
    assert client.get(f"/p/{pid}/lyrics").status_code == 200
    assert client.get(f"/p/{pid}/A").status_code == 200
    assert client.get(f"/p/{pid}/B").status_code == 200
    assert client.get("/static/share.js").status_code == 200


def test_publish_transposes_part_according_to_plan(client):
    create_song(client)
    listing = list_plans(client).get_json()["listing"]
    # 选一个 A 有效移位为 +12（A 升八度）而 B 不动的方案
    plan = next(p for p in listing["plans"] if p["shiftA"] == 12 and p["shiftB"] == 0)
    r = publish(client, listing["id"], plan["id"], part="A")
    assert r.status_code == 200
    pid = r.get_json()["publication"]["id"]
    snap = client.get(f"/api/publications/{pid}").get_json()["publication"]
    assert [n["pitch"] for n in snap["parts"]["A"]["notes"]] == ["C5", "C5", "E5"]
    assert [n["midi"] for n in snap["parts"]["A"]["notes"]] == [72, 72, 76]
    # B 未移位
    assert [n["pitch"] for n in snap["parts"]["B"]["notes"]] == ["C3", "G3", "C3"]


def test_publish_unknown_listing_and_bad_part(client):
    create_song(client)
    r = publish(client, "deadbeefdeadbeef", 0)
    assert r.status_code == 409 and "重新" in r.get_json()["error"]
    listing = list_plans(client).get_json()["listing"]
    r = publish(client, listing["id"], 0, part="C")
    assert r.status_code == 400
    r = publish(client, listing["id"], 999, part="A")
    assert r.status_code == 400 and "不在本次列出" in r.get_json()["error"]


def test_publish_after_range_change_is_blocked_and_creates_nothing(client):
    create_song(client)
    listing = list_plans(client).get_json()["listing"]
    plan_id = identity_plan(listing)["id"]
    ok = publish(client, listing["id"], plan_id, "A")
    assert ok.status_code == 200
    assert len(server.PUBLICATIONS) == 1

    # 助教把 A 最高音改成 C7（与列方案时的 C6 不同），再用旧方案发谱
    changed = {"A": {"low": "G3", "high": "C7"}, "B": WIDE_RANGES["B"]}
    r = publish(client, listing["id"], plan_id, "A", ranges=changed)
    assert r.status_code == 409
    assert "音域" in r.get_json()["error"] and "重新选调" in r.get_json()["error"]
    assert len(server.PUBLICATIONS) == 1  # 本次不发新谱
    # 旧链接快照不受影响
    old_pid = ok.get_json()["publication"]["id"]
    assert client.get(f"/api/publications/{old_pid}").status_code == 200


def test_publish_after_score_edit_is_blocked_then_new_links_coexist(client):
    """题述关键实测路径：列方案 → 发旧谱 → 改底谱 → 旧方案被拦 →
    重新选调发新谱 → 新旧链接各自打开当时快照。"""
    create_song(client)  # A: C4:2 C4:2 E4:4；共有起拍 [0,2,4]；首次对位 [0,2]
    listing1 = list_plans(client).get_json()["listing"]
    p1_id = identity_plan(listing1)["id"]
    old = publish(client, listing1["id"], p1_id, part="A")
    assert old.status_code == 200
    old_pid = old.get_json()["publication"]["id"]
    old_snap = client.get(f"/api/publications/{old_pid}").get_json()["publication"]
    assert [n["dur"] for n in old_snap["parts"]["A"]["notes"]] == [2, 2, 4]
    assert old_snap["alignment"] == [0, 2]

    # 助教改底谱：合并 A 的前两个同高 C4 → A: C4:4 E4:4；第 2 格起拍消失，对位重排为 [0,4]
    r = client.post("/api/edit", json={"voice": "A", "op": "merge", "index": 0})
    assert r.status_code == 200
    assert r.get_json()["state"]["alignment"] == [0, 4]

    # 用列方案 1 的旧快照再发谱 → 409 要求重新选调，且不产生新记录
    blocked = publish(client, listing1["id"], p1_id, part="A")
    assert blocked.status_code == 409
    body = blocked.get_json()
    assert "底谱" in body["error"] and "重新选调" in body["error"]
    assert len(server.PUBLICATIONS) == 1

    # 重新列方案（新指纹、新 listing、plan id 重新从 0 开始）
    listing2 = list_plans(client).get_json()["listing"]
    assert listing2["id"] != listing1["id"]
    p2_id = identity_plan(listing2)["id"]
    new = publish(client, listing2["id"], p2_id, part="A")
    assert new.status_code == 200, new.get_data(as_text=True)
    new_pid = new.get_json()["publication"]["id"]
    assert new_pid != old_pid

    # 新链接打开的是改谱后的分谱与新对位
    new_snap = client.get(f"/api/publications/{new_pid}").get_json()["publication"]
    assert [(n["pitch"], n["dur"]) for n in new_snap["parts"]["A"]["notes"]] == [
        ("C4", 4), ("E4", 4)]
    assert new_snap["alignment"] == [0, 4]

    # 旧链接仍是改谱前的当时分谱（不可变）
    old_snap2 = client.get(f"/api/publications/{old_pid}").get_json()["publication"]
    assert [(n["pitch"], n["dur"]) for n in old_snap2["parts"]["A"]["notes"]] == [
        ("C4", 2), ("C4", 2), ("E4", 4)]
    assert old_snap2["alignment"] == [0, 2]

    # 两次发谱都在历次列表中，最新在前；四个只读页面均 200
    lst = client.get("/api/publishes").get_json()["publishes"]
    assert [p["id"] for p in lst] == [new_pid, old_pid]
    for pid in (old_pid, new_pid):
        assert client.get(f"/p/{pid}").status_code == 200
        assert client.get(f"/p/{pid}/lyrics").status_code == 200


def test_old_links_survive_reset_and_continue_during_runtime(client):
    create_song(client)
    listing = list_plans(client).get_json()["listing"]
    pid = publish(client, listing["id"], identity_plan(listing)["id"], "B"
                  ).get_json()["publication"]["id"]
    # 助教清空工作台（不是重启进程）：旧链接与快照仍在
    assert client.post("/api/reset").status_code == 200
    assert client.get(f"/api/publications/{pid}").status_code == 200
    assert client.get(f"/p/{pid}").status_code == 200
    # 但没有底谱时不能再列方案/发谱
    assert list_plans(client).status_code == 409
    r = publish(client, listing["id"], 0, "B")
    assert r.status_code == 409 and "清空" in r.get_json()["error"]


def test_unknown_publication_404(client):
    assert client.get("/api/publications/nope").status_code == 404
    assert client.get("/p/nope").status_code == 404
    assert client.get("/p/nope/lyrics").status_code == 404
    assert client.get("/p/nope/ZZ").status_code == 404
