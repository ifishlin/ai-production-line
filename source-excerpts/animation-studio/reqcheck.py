"""回覆的三關檢查（requests/spec.json envelope.check）：① 合法 JSON＋信封四欄位、request 對得上 ② result 照 result_schema ③ 這份 request 自己的檢查。
    check(ep, rid, text, stem) → {"ok", "errors": [...], "parsed": {...}}
result_schema 是「長得像結果的例子」：dict 的每個 key 都要有；字串裡有「｜」的是列舉（值要是其中一個）；list 非空時每個元素照第一個例子比；數字、布林比型別。
③ 的檢查寫在 STEP_CHECKS（rid → 函式 (ep, result) → 錯誤清單）；沒寫的只過前兩關。字在 text.json 的 reqcheck。"""
import json
import re

import core

RC = core.T["reqcheck"]
SPEC = json.loads((core.HERE / "requests/spec.json").read_text())
REQS = {r["id"]: r for r in SPEC["requests"]}


def parse(text):
    """模型可能加 ``` 圍欄或前後文字：取第一個 { 到最後一個 }。"""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ValueError(RC["no_json"])
    try:
        return json.loads(t[a:b + 1])
    except json.JSONDecodeError:   # 2026-12-10 EP8 R2：結尾多一個 }，內容完整 → 讀到第一個完整的 JSON 就停
        return json.JSONDecoder().raw_decode(t[a:])[0]


def schema_of(rid):
    r = REQS.get(rid)
    if not r:
        return None
    s = r.get("result_schema")
    if isinstance(s, str) and r.get("same_as"):
        s = REQS[r["same_as"]].get("result_schema")
    return s if isinstance(s, (dict, list)) else None


def _match(example, value, path, errors):
    if isinstance(example, dict):
        if not isinstance(value, dict):
            return errors.append(RC["type"].format(path=path, want="object"))
        for k, ex in example.items():
            if k.startswith("<"):   # <照片>：任意 key
                for kk, vv in value.items():
                    _match(ex, vv, f"{path}.{kk}", errors)
                continue
            if k not in value:
                errors.append(RC["missing"].format(path=f"{path}.{k}"))
            else:
                _match(ex, value[k], f"{path}.{k}", errors)
    elif isinstance(example, list):
        if not isinstance(value, list):
            return errors.append(RC["type"].format(path=path, want="array"))
        if example and value:
            for i, v in enumerate(value):
                _match(example[0], v, f"{path}[{i}]", errors)
    elif isinstance(example, bool):
        if not isinstance(value, bool):
            errors.append(RC["type"].format(path=path, want="boolean"))
    elif isinstance(example, (int, float)):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            errors.append(RC["type"].format(path=path, want="number"))
    elif isinstance(example, str):
        sep = RC["enum_sep"]
        if sep in example and isinstance(value, str) and value and not any(value == x.strip() for x in example.split(sep)):
            opts = [x.strip() for x in example.split(sep)]
            if all(len(o) <= 8 for o in opts):   # 短選項才當列舉；長句子只是說明
                errors.append(RC["enum"].format(path=path, value=value[:20], options=sep.join(opts)))


# ---------- ③ 每份 request 自己的檢查 ----------
def _ids(xs, key):
    return [str(x.get(key)) for x in xs if isinstance(x, dict)]


def c_R9(ep, res):
    s = core.load(ep, "script.json", {})
    want = [str(ln.get("id")) for sc in s.get("scenes", []) for ln in sc.get("lines", []) if isinstance(ln, dict)]
    sent = [x for x in _inputs().get("lines", []) if isinstance(x, dict)]   # 只送幾句時（其他句標不回傳）：只要回那幾句
    if any(x.get(core.T["reqtext"]["no_return"]) for x in sent):
        want = [str(x.get("id")) for x in sent if not x.get(core.T["reqtext"]["no_return"])]
    got = _ids(res.get("lines", []), "id")
    errs = []
    if want and set(want) != set(got):
        errs.append(RC["ids_differ"].format(missing=len(set(want) - set(got)), extra=len(set(got) - set(want))))
    errs += [RC["empty_line"].format(id=x.get("id")) for x in res.get("lines", []) if isinstance(x, dict) and not str(x.get("text", "")).strip()]
    return errs


def c_facts_n(ep, res):
    ns = [x.get("n") for x in res.get("facts", []) if isinstance(x, dict)]
    errs = []
    if len(ns) != len(set(ns)):
        errs.append(RC["dup_n"])
    if any(not isinstance(n, int) for n in ns):
        errs.append(RC["n_not_int"])
    return errs


def c_verdicts(ep, res):
    opts = core.T["reqtext"]["verdicts"]
    errs = []
    for x in res.get("results", []):
        if not isinstance(x, dict):
            continue
        if x.get("verdict") not in opts:
            errs.append(RC["bad_verdict"].format(n=x.get("n"), v=x.get("verdict")))
        if x.get("verdict") in core.T["reqtext"]["notable_verdicts"] and not x.get("fix"):
            errs.append(RC["need_fix"].format(n=x.get("n")))
    return errs


def c_R8(ep, res):
    pat = re.compile(core.rules_of(8)["params"].get("line_id", r"^\d+-\d{2}[a-z]?$"))
    errs = []
    for seg in res.get("segments", []):
        if not isinstance(seg, dict):
            continue
        if seg.get("action"):
            errs.append(RC["has_action"].format(n=seg.get("n")))
        for ln in seg.get("lines", []):
            if isinstance(ln, dict) and not pat.match(str(ln.get("id", ""))):
                errs.append(RC["bad_line_id"].format(id=ln.get("id")))
    order = [ln.get("id") for seg in res.get("segments", []) if isinstance(seg, dict) for ln in seg.get("lines", []) if isinstance(ln, dict)]
    places = {p.get("name") for p in res.get("places", []) if isinstance(p, dict)}
    covered = []
    for sc in res.get("scenes", []):
        if not isinstance(sc, dict):
            continue
        a, b = (sc.get("lines") or {}).get("from"), (sc.get("lines") or {}).get("to")
        if a not in order or b not in order or order.index(a) > order.index(b):
            errs.append(RC["scene_range"].format(id=sc.get("id")))
            continue
        covered += order[order.index(a):order.index(b) + 1]
        if sc.get("kind") == RC["real_kind"] and (sc.get("place") not in places or not sc.get("time")):
            errs.append(RC["scene_place"].format(id=sc.get("id")))
    if not errs and covered != order:
        errs.append(RC["scene_cover"])
    return errs


def c_R17f(ep, res):
    import images
    cid = next((r.get("cid") for r in core.req_list(ep) if r.get("rid") == "R17f" and r.get("status") == "sending"), None)
    cells = [c["cid"] for c in core.cells(ep, active_only=False)]
    hit = next((c for c in cells if images.record(ep, c, res.get("image"))), None)
    errs = []
    if not hit:
        errs.append(RC["fix_no_image"].format(iid=res.get("image")))
    elif not (core.ROOT / images.record(ep, hit, res["image"])["path"]).exists():
        errs.append(RC["fix_no_file"].format(iid=res.get("image")))
    elif res.get("from") and not images.record(ep, hit, res["from"]):
        errs.append(RC["fix_bad_from"].format(iid=res.get("from")))
    return errs


def c_R10(ep, res):
    bad = core.rules_of(10)["params"].get("forbidden_in_names", [])
    errs = []
    for sc in res.get("scenes", []):
        for who in (sc.get("cast") or []) + (sc.get("props") or []):
            name = who.get("who", "") if isinstance(who, dict) else str(who)
            if any(b in name for b in bad):
                errs.append(RC["name_decorated"].format(scene=sc.get("id"), name=name[:20]))
    return errs


SILENT_MAX = 2   # 2026-12-08 使用者試第 16 場：沒有旁白的格子一場最多 2 張、不能是第一張


def _silent(s):
    return str(s.get("silent", "")).strip().lower() in ("true", "1", "yes")


FACING_DEG = {"E": 0, "NE": 45, "N": 90, "NW": 135, "W": 180, "SW": 225, "S": 270, "SE": 315}
AZ_ORDER = ["front", "front34", "side", "back34", "back"]


def _azimuth_calc(s, blocking):
    """照地圖算 azimuth（2026-12-11 使用者：程式能算的程式算）：主體格子、面向（blocking 在這格 t 的位置）和相機格子 → front…back。
    回 (算出來的, 主體名, 主體格, 面向)；資料不齊回 None。"""
    import geo15
    SS = geo15.SS
    cam = SS.xy((s.get("camera") or {}).get("cell"))
    sub = str(s.get("subject") or "")
    who = max((b for b in blocking or [] if isinstance(b, dict) and b.get("who") and str(b["who"]) in sub), key=lambda b: len(str(b["who"])), default=None)
    if cam is None or not who:
        return None
    try:
        t = float(s.get("t") or 0)
    except (TypeError, ValueError):
        t = 0
    p = None   # 這格時間點（沒有剛好的就取之前最近的）站的那一筆
    for q in who.get("path") or []:
        try:
            if isinstance(q, dict) and float(q.get("t")) <= t and (p is None or float(q.get("t")) >= float(p.get("t"))):
                p = q
        except (TypeError, ValueError):
            continue
    if not p:
        return None
    cell = p.get("cell")
    xy = SS.xy(cell)
    f = FACING_DEG.get(str(p.get("facing", "")).upper())
    if xy is None or f is None:
        return None
    v = SS.facing_deg(xy, cam)
    if v is None:
        return None
    rel = abs(((v - f) + 180) % 360 - 180)   # 0＝相機在正前方、180＝正後方
    return AZ_ORDER[min(4, int((rel + 22.5) // 45))], who["who"], cell, p.get("facing")


def _shot_fields(s, label, blocking):
    """每格欄位：選項對不對（params.enums）、azimuth 跟地圖算的差幾級（講解格不算）。"""
    P = core.rules_of(13)["params"]
    errs = []
    ex = _true(s.get("explain"))
    for k, opts in (P.get("enums") or {}).items():
        v = str(s.get(k) or "").strip()
        if v and v != "N/A" and v not in opts:
            errs.append(RC["enum_bad"].format(id=label, field=k, v=v, options="／".join(opts)))
        elif not v and not ex and k != "screen_direction":
            errs.append(RC["enum_bad"].format(id=label, field=k, v="", options="／".join(opts)))
    if not ex:
        calc = _azimuth_calc(s, blocking)
        got = str(s.get("azimuth") or "")
        if calc and got in AZ_ORDER and abs(AZ_ORDER.index(calc[0]) - AZ_ORDER.index(got)) > int(P.get("camera_sentences", {}).get("azimuth_tolerance", 1)):
            errs.append(RC["azimuth_calc"].format(id=label, got=got, want=calc[0], cam=(s.get("camera") or {}).get("cell"), who=calc[1], cell=calc[2], facing=calc[3]))
    return errs


def _forbidden(s):
    """禁用樣式；講解格講真實地理的地圖可以寫東西南北（2026-12-11）。"""
    import cellrules
    hit = cellrules.forbidden_hits(s.get("prompt_zh") or "")
    if _true(s.get("explain")):
        hit = [w for w in hit if "東西南北" not in w]
    return hit


def c_shots(ep, res):
    errs = []
    shots = [s for s in res.get("shots", []) if isinstance(s, dict)]
    for s in shots:
        if not s.get("narration") and not _silent(s):
            errs.append(RC["shot_no_narr"].format(id=s.get("id")))
        hit = _forbidden(s)   # 禁用樣式在寫字的這一步就查（2026-12-08）
        if hit:
            errs.append(RC["forbidden"].format(id=s.get("id"), words=RC["list_sep"].join(hit)))
        errs += _shot_fields(s, s.get("id"), res.get("blocking"))
        errs += _names_check(ep, s)
        errs += _kind_check(ep, s)
    main = [s for s in shots if str(s.get("variant_of", "N/A")) == "N/A"]
    if main and _silent(main[0]):
        errs.append(RC["silent_first"].format(id=main[0].get("id")))
    n = sum(_silent(s) for s in main)
    if n > SILENT_MAX:
        errs.append(RC["silent_too_many"].format(n=n, m=SILENT_MAX))
    sc = next((x for x in core.load(ep, "breakdown.json", {}).get("scenes", []) if x.get("id") == res.get("scene_id")), None)
    if sc and main:   # 整場旁白依序接起來要一字不差（擋重複、漏句、拆句）
        pol = {x["id"]: x["text"] for x in core.load(ep, "polish.json", {}).get("lines", [])}
        want = [pol.get(l, "") for l in sc.get("lines", [])]
        got = [t for s in main for t in (s.get("narration") or [])]
        if any(want) and want != got:
            errs.append(RC["narr_not_match"])
    if sc:
        errs += _explain_check(ep, sc["id"], main)
    return errs


def _explain_check(ep, scene, main):
    """講解格（2026-12-11 使用者）：R13x 定的句子都要落在 explain 格裡；explain 格相機 N/A、故事格相機不是 N/A；解說場最多開頭、結尾各一格故事格。"""
    import reqbuild
    ex = reqbuild.explain_of(ep, scene)
    errs = []
    is_ex = lambda s: _true(s.get("explain"))   # noqa: E731
    for s in main:
        cell = str((s.get("camera") or {}).get("cell", "")).strip().upper()
        if is_ex(s) and cell not in ("N/A", ""):
            errs.append(RC["explain_camera"].format(id=s.get("id")))
        if not is_ex(s) and cell in ("N/A", "") and not _silent(s):
            errs.append(RC["story_camera"].format(id=s.get("id")))
    for l in ex["lines"]:
        hit = [s for s in main if l["text"] and l["text"] in (s.get("narration") or [])]
        if hit and not any(is_ex(s) for s in hit):
            errs.append(RC["explain_line"].format(id=l["id"], cell=hit[0].get("id")))
    if ex["mode"] == "解說" and main:
        story = [i for i, s in enumerate(main) if not is_ex(s)]
        bad = [main[i].get("id") for i in story if i not in (0, len(main) - 1)]
        if bad:
            errs.append(RC["explain_scene_story"].format(ids=RC["list_sep"].join(bad)))
    return errs


def c_R13x(ep, res):
    bd = core.load(ep, "breakdown.json", {}).get("scenes", [])
    want = [str(x.get("id")) for x in bd]
    got = [str(s.get("id")) for s in res.get("scenes", []) if isinstance(s, dict)]
    errs = []
    if sorted(got) != sorted(want) or len(got) != len(set(got)):
        errs.append(RC["ids_differ"].format(missing=RC["list_sep"].join(sorted(set(want) - set(got))) or "—", extra=RC["list_sep"].join(sorted(set(got) - set(want))) or "—"))
    mode = {str(s.get("id")): s.get("mode") for s in res.get("scenes", []) if isinstance(s, dict)}
    lines = {l: str(x.get("id")) for x in bd for l in (x.get("lines") or [])}
    for l in res.get("lines", []):
        if not isinstance(l, dict):
            continue
        sc = lines.get(str(l.get("id")))
        if not sc or sc != str(l.get("scene")):
            errs.append(RC["r13x_line"].format(id=l.get("id"), scene=l.get("scene")))
        elif mode.get(sc) != "實景":
            errs.append(RC["r13x_line_mode"].format(id=l.get("id"), scene=sc))
    return errs


def _kind_check(ep, s):
    """subject_kind 跟名冊對得上（2026-12-12）：名冊是角色、動物的主體要填 人；道具、地點要填 物。名冊找不到的不查。講解格不查。"""
    import names as NM
    if _true(s.get("explain")) or not NM.has(ep):
        return []
    e = NM.by_name(NM.load(ep)).get(str(s.get("subject") or "").strip())
    if not e:
        return []
    want = "人" if e.get("kind") in ("角色", "動物") else "物" if e.get("kind") in ("道具", "地點") else None
    got = str(s.get("subject_kind") or "").strip()
    return [RC["kind_bad"].format(id=s.get("id"), subject=s.get("subject"), kind=e.get("kind"), want=want, got=got)] if want and got != want else []


def _names_check(ep, s):
    """第 13 步 cast.who、props 只能用這集名字清單裡的名字（2026-12-08 使用者）；這集還沒有名字清單就不查。
    有名冊（2026-12-09）：只認名冊的名字（固定角色也要在名冊裡）、擋群體的統稱、群體成員要標 member_pick。"""
    import names as NM
    import reqbuild
    names = {x["name"] for x in reqbuild.ref_names(ep)}
    if not names:
        return []
    codes = {c.get("code") for c in reqbuild.settings(ep).get("characters", [])}
    if NM.has(ep):
        codes = set()
        grp = {g["name"]: g["members"] for g in NM.groups(ep)}
        member = {m for ms in grp.values() for m in ms}
        used = [str(c.get("who", "") if isinstance(c, dict) else c).split("（")[0].strip() for c in s.get("cast") or []] + list(s.get("props") or [])
        out0 = [core.T["names"]["group_used"].format(id=s.get("id"), name=w, members=RC["list_sep"].join(grp[w])) for w in used if w in grp]
        out0 += [RC["member_pick"].format(id=s.get("id"), who=c.get("who")) for c in s.get("cast") or []
                 if isinstance(c, dict) and (c.get("who") in member) != (c.get("member_pick") in RC["member_pick_values"])]
        scene = (((CTX.get("obj") or {}).get("inputs") or {}).get("scene") or {}).get("id")   # 第 13 步這一輪是哪一場
        mul = NM.multi(ep, scene) if scene else {}
        pick = s.get("ref_pick") if isinstance(s.get("ref_pick"), dict) else {}
        out0 += [core.T["names"]["pick_need"].format(id=s.get("id"), name=w, refs=RC["list_sep"].join(mul[w])) for w in dict.fromkeys(used) if w in mul and pick.get(w) not in mul[w]]
        if out0:
            return out0
    who = [str(c.get("who", "") if isinstance(c, dict) else c).split("（")[0].strip() for c in s.get("cast") or []]
    bad = [w for w in who if w and w not in names and w not in codes]
    badp = [p for p in (s.get("props") or []) if p not in names]
    out = []
    if bad:
        out.append(RC["cast_unknown"].format(id=s.get("id"), who=RC["list_sep"].join(bad)))
    if badp:
        out.append(RC["props_unknown"].format(id=s.get("id"), props=RC["list_sep"].join(badp)))
    return out


FIVE = ("shot_size", "azimuth", "angle", "screen_direction", "cast")


def _five(s):
    who = sorted({(c.get("who", "") if isinstance(c, dict) else str(c)).split("（")[0].strip() for c in (s.get("cast") or [])})
    return tuple(who if k == "cast" else s.get(k) for k in FIVE)


CTX = {}   # 這次檢查的 request 物件（check() 設；第 13 步要知道是哪一輪）


def c_round(ep, res):
    """第 13 步第 2 輪以後（2026-12-08 輪數不固定）：照 sb_rounds.json 那一輪的紀錄檢查，不看 label 字尾。
    id 要是這一輪的主格、每個都要回、旁白跟主格一樣；類型 must_differ 的，五項不能跟這組前面任何一版相同（no_better 的格不比）。"""
    import rounds
    import cellrules
    RS = core.T["sbrounds"]
    rid = (CTX.get("obj") or {}).get("round")
    if not rid:
        return [RS["no_round"].format(rid=(CTX.get("obj") or {}).get("rid", ""))]
    rnd = rounds.get(ep, rid)
    ty = rounds.types()[rnd["type"]]
    cells = {c["cid"]: c for c in core.cells(ep)}
    order = {x["id"]: x["n"] for x in rounds.listing(ep, rnd["scene"])}
    grp = rounds.groups(ep, rnd["scene"])
    errs, got = [], set()
    lab = {cells[x]["label"]: x for x in rnd["cells"] if x in cells}   # 模型有時回主格 label：兩種都認
    for s in res.get("shots", []):
        if not isinstance(s, dict):
            continue
        cid = s.get("id")
        cid = cid if cid in cells else lab.get(cid, cid)
        if cid not in rnd["cells"] or cid not in cells:
            errs.append(RS["bad_id"].format(id=cid))
            continue
        got.add(cid)
        base = cells[cid]
        if (s.get("narration") or []) != (base.get("narration") or []):
            errs.append(RS["narr"].format(id=base["label"]))
        if _true(s.get("no_better")):
            continue
        if _true((base.get("info") or {}).get("explain")):   # 講解格（2026-12-11）：照主格
            s = {**s, "explain": "true"}
        hit = _forbidden(s)   # 禁用樣式在寫字的這一步就查（2026-12-08）
        if hit:
            errs.append(RC["forbidden"].format(id=base["label"], words=RC["list_sep"].join(hit)))
        errs += _shot_fields(s, base["label"], res.get("blocking"))
        if _true(s.get("explain")) and str((s.get("camera") or {}).get("cell", "")).strip().upper() not in ("N/A", ""):
            errs.append(RC["explain_camera"].format(id=base["label"]))
        if ty.get("must_differ"):
            f = rounds.five(s)
            for c in grp.get(cid, []):
                if order.get((c.get("info") or {}).get("round"), 0) < rnd["n"] and f == rounds.five(c.get("info") or {}):
                    errs.append(RS["same_five"].format(id=base["label"], v=c["label"]))
    miss = [cells[x]["label"] for x in rnd["cells"] if x in cells and x not in got]
    if miss:
        errs.append(RS["missing"].format(n=len(miss), first=miss[0]))
    return errs


def _true(v):
    return str(v).strip().lower() in ("true", "1", "yes")


def c_R15(ep, res):
    """第 15 步回覆：id 對得到、每格都回；每格規則在 cellrules.py（跟檢查點同一份）。"""
    import cellrules
    errs = []
    cells = {c["cid"]: c for c in core.cells(ep)}
    shots = [s for s in res.get("shots", []) if isinstance(s, dict)]
    ctx = cellrules.context(ep, {str(cells[s["id"]].get("seg")) for s in shots if s.get("id") in cells})
    got = set()
    import names as NM
    actx = __import__("attach").context(ep) if NM.has(ep) else None
    for s in shots:
        c = cells.get(s.get("id"))
        if not c:
            errs.append(RC["r15_bad_id"].format(id=s.get("id")))
            continue
        got.add(c["cid"])
        if actx:   # 有名冊：參考圖、比例句是程式算的，回覆只有背景句
            a = __import__("attach").of_cell(ep, c, actx)
            s = {**s, "refs": a["refs"], "scale_zh": a["scale_zh"]}
            errs += cellrules.check_view(cellrules.view_of_reply(c, s), ctx, only=("present", "forbidden", "camera", "english"))
        else:
            errs += cellrules.check_view(cellrules.view_of_reply(c, s), ctx)
    # 漏格不擋（2026-12-17：EP3-10 20 格的場三次都漏 1～2 格，整份重送又漏別格）：採用回了的，run.py 只補送沒回的那幾格（patch）
    return errs


def c_R20(ep, res):
    errs = []
    cells = res.get("cells") or {}
    want = _r20_want(ep)
    if want and set(cells) != want:
        errs.append(RC["cells_differ"].format(missing=len(want - set(cells)), extra=len(set(cells) - want)))
    layers = core.CP.get("sfx_layers", [])
    sounds = res.get("sounds") or {}   # 2026-12-06 起整集一份：同樣的聲音在 sounds 寫一次，格子只引用 key
    for key, s in sounds.items():
        if not isinstance(s, dict):
            continue
        if s.get("desc") and re.search(RC["cjk_re"], s["desc"]):
            errs.append(RC["desc_not_english"].format(cell=key, name=s.get("name")))
        loud = sorted(set(m.lower() for m in re.findall(RC["loud_re"], s.get("desc") or "", re.I)))
        if loud:
            errs.append(RC["desc_loud"].format(key=key, words=RC["list_sep"].join(loud)))
        if s.get("layer") not in layers:
            errs.append(RC["layer_bad"].format(cell=key, name=s.get("name"), v=s.get("layer")))
    used = set()
    for cid, cues in cells.items():
        for q in cues if isinstance(cues, list) else []:
            if not isinstance(q, dict):
                continue
            used.add(q.get("sound"))
            if q.get("sound") not in sounds:
                errs.append(RC["sound_missing"].format(cell=cid, key=q.get("sound")))
            if q.get("priority") not in RC["priorities"]:
                errs.append(RC["priority_bad"].format(cell=cid, name=q.get("sound"), v=q.get("priority")))
    unused = sorted(set(sounds) - used)
    if unused:
        errs.append(RC["sound_unused"].format(keys=RC["list_sep"].join(unused)))
    return errs


def c_R22f(ep, res):
    """特效（2026-12-17）：格子是送去的、效果和參數在目錄裡、at＋dur 不超過格長、why 不空。"""
    errs = []
    row = next((r for r in core.req_list(ep) if r.get("rid") == "R22f" and r.get("status") == "sending"), None) \
        or next((r for r in core.req_list(ep) if r.get("rid") == "R22f"), None)
    try:
        obj = json.loads((core.req_dir(ep) / f"{row['id']}_request.json").read_text()) if row else {}
    except (OSError, ValueError):
        obj = {}
    lens = {c["cid"]: c.get("cell_dur") for c in (obj.get("inputs") or {}).get("cells", []) if isinstance(c, dict)}
    cat = core.rules_of(22)["params"].get("fx_catalog", {})
    for cid, xs in (res.get("cells") or {}).items():
        if lens and cid not in lens:
            errs.append(RC["fx_cell"].format(cell=cid))
            continue
        moves = [q for q in (xs if isinstance(xs, list) else []) if isinstance(q, dict) and (cat.get(q.get("fx")) or {}).get("type") == "move"]
        if len(moves) > 1:
            errs.append(RC["fx_two_moves"].format(cell=cid))
        for q in xs if isinstance(xs, list) else []:
            if not isinstance(q, dict):
                continue
            fx = q.get("fx")
            if fx not in cat:
                errs.append(RC["fx_bad"].format(cell=cid, fx=fx))
                continue
            for k, allowed in cat[fx].get("params", {}).items():
                if q.get(k) not in allowed:
                    errs.append(RC["fx_param"].format(cell=cid, fx=fx, k=k, v=q.get(k)))
            if cat[fx].get("type") == "move":   # 運鏡（2026-12-17）：整格，不看 at／dur
                tg = q.get("target")
                if "target" in cat[fx] and not (isinstance(tg, list) and len(tg) == 2 and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in tg)):
                    errs.append(RC["fx_target"].format(cell=cid, v=tg))
                if not str(q.get("why") or "").strip():
                    errs.append(RC["fx_why"].format(cell=cid))
                continue
            try:
                at, dur = float(q.get("at")), float(q.get("dur"))
            except (TypeError, ValueError):
                at, dur = -1, 0
            ln = lens.get(cid)
            if at < 0 or dur <= 0 or (ln and at + dur > float(ln) + 0.05):
                errs.append(RC["fx_time"].format(cell=cid, at=q.get("at"), dur=q.get("dur"), len=ln))
            if not str(q.get("why") or "").strip():
                errs.append(RC["fx_why"].format(cell=cid))
    return errs


def _sent_cells(ep, rid):
    row = next((r for r in core.req_list(ep) if r.get("rid") == rid and r.get("status") == "sending"), None) \
        or next((r for r in core.req_list(ep) if r.get("rid") == rid), None)
    try:
        obj = json.loads((core.req_dir(ep) / f"{row['id']}_request.json").read_text()) if row else {}
    except (OSError, ValueError):
        obj = {}
    return {c["cid"]: c for c in (obj.get("inputs") or {}).get("cells", []) if isinstance(c, dict)}


def c_R17s(ep, res, rid="R17s"):
    """旁白對照科普查核（2026-12-17）：格子是送去的、quote 在旁白裡、kind 三選一。"""
    errs, cs = [], _sent_cells(ep, rid)
    for q in res.get("items") or []:
        c = cs.get(q.get("cid"))
        if cs and c is None:
            errs.append(RC["fx_cell"].format(cell=q.get("cid")))
            continue
        if c is not None and str(q.get("quote") or "") not in "".join(c.get("narration") or []):
            errs.append(RC["list_quote"].format(cell=q.get("cid"), quote=q.get("quote")))
        if q.get("kind") not in ("不一致", "沒照建議", "沒查核"):
            errs.append(RC["list_kind"].format(cell=q.get("cid"), kind=q.get("kind")))
    return errs


def c_R17t(ep, res, rid="R17t"):
    """時間線（2026-12-17）：格子是送去的、quote 在畫面描述或 prompt 裡。"""
    errs, cs = [], _sent_cells(ep, rid)
    for q in res.get("items") or []:
        c = cs.get(q.get("cid"))
        if cs and c is None:
            errs.append(RC["fx_cell"].format(cell=q.get("cid")))
            continue
        w = q.get("where")
        if w not in ("picture", "prompt"):
            errs.append(RC["list_kind"].format(cell=q.get("cid"), kind=w))
        elif c is not None and str(q.get("quote") or "") not in str(c.get(w) or ""):
            errs.append(RC["list_quote"].format(cell=q.get("cid"), quote=q.get("quote")))
    return errs


def c_R13m(ep, res):
    """建議合併格子（2026-12-17）：cids 是送去的、同一場、播放順序相連；keep 在 cids 裡。"""
    errs, cs = [], _sent_cells(ep, "R13m")
    order = list(cs)
    for q in res.get("items") or []:
        ids = list(q.get("cids") or [])
        bad = [i for i in ids if i not in cs]
        if len(ids) < 2 or bad:
            errs.append(RC["fx_cell"].format(cell="、".join(bad or ids)))
            continue
        pos = [order.index(i) for i in ids]
        if pos != list(range(pos[0], pos[0] + len(ids))) or len({str(cs[i].get("seg")) for i in ids}) > 1:
            errs.append(RC["merge_not_adjacent"].format(cells="、".join(ids)))
        if q.get("keep") not in ids:
            errs.append(RC["merge_keep"].format(cells="、".join(ids), keep=q.get("keep")))
        if q.get("level") not in ("建議", "可合可不合"):
            errs.append(RC["list_kind"].format(cell="、".join(ids), kind=q.get("level")))
    return errs


def _r20_want(ep):
    """正在檢查的那份 R20 單（sending 的，沒有就最新的）當初附了哪些格：從 request.json 的 inputs.cells 讀（跟 c_R17c 同一套）。"""
    row = next((r for r in core.req_list(ep) if r.get("rid") == "R20" and r.get("status") == "sending"), None) \
        or next((r for r in core.req_list(ep) if r.get("rid") == "R20"), None)
    try:
        obj = json.loads((core.req_dir(ep) / f"{row['id']}_request.json").read_text()) if row else {}
    except (OSError, ValueError):
        obj = {}
    return {c["cid"] for c in (obj.get("inputs") or {}).get("cells", []) if isinstance(c, dict)}


def c_R25(ep, res):
    s = core.load(ep, "script.json", {})
    want = {str(ln.get("id")) for sc in s.get("scenes", []) for ln in sc.get("lines", []) if isinstance(ln, dict)}
    got = set(_ids(res.get("lines", []), "id"))
    return [RC["ids_differ"].format(missing=len(want - got), extra=len(got - want))] if want and want != got else []


def c_R11(ep, res):
    import reqcheck_r11
    errs = reqcheck_r11.check(ep, res)
    want = {x.get("map") for x in _inputs().get("scenes", []) if isinstance(x, dict) and x.get("map")}   # 地圖代號要照分場表編的
    if want:
        errs += [RC["map_id"].format(id=m.get("id"), want=RC["list_sep"].join(sorted(want))) for m in res.get("maps", []) if isinstance(m, dict) and m.get("id") not in want]
    return errs


def c_R17c(ep, res):
    """環境一致性（2026-12-04）：baseline 和每個 issue 的 images、baseline 都要是這一場附上的格號（從那張單的 request.json 讀）。"""
    row = next((r for r in core.req_list(ep) if r.get("rid") == "R17c" and r.get("status") == "sending"), None) \
        or next((r for r in core.req_list(ep) if r.get("rid") == "R17c"), None)
    try:
        obj = json.loads((core.req_dir(ep) / f"{row['id']}_request.json").read_text()) if row else {}
    except (OSError, ValueError):
        obj = {}
    cids = {c["cid"] for c in obj.get("cells", [])}
    if not cids:
        return []
    errs = []
    for k, v in (res.get("baseline") or {}).items():
        if v and v not in cids:
            errs.append(RC["consist_bad_cid"].format(where=f"baseline.{k}", cid=v))
    for i, s in enumerate(res.get("issues") or []):
        for v in s.get("images") or []:
            if v not in cids:
                errs.append(RC["consist_bad_cid"].format(where=f"issues[{i}].images", cid=v))
        if s.get("baseline") and s["baseline"] not in cids:
            errs.append(RC["consist_bad_cid"].format(where=f"issues[{i}].baseline", cid=s["baseline"]))
    return errs


def c_R17g(ep, res):
    """整場修（2026-12-04）：每張 images 都是那一格的候選圖、檔案存在。"""
    import images
    errs = []
    for i, x in enumerate(res.get("images") or []):
        rec = images.record(ep, x.get("cid"), x.get("iid"))
        if not rec or not (core.ROOT / rec["path"]).exists():
            errs.append(RC["cfix_no_image"].format(i=i, iid=x.get("iid"), cid=x.get("cid")))
    return errs


def c_R8c(ep, res):
    bad = core.rules_of(10)["params"].get("forbidden_in_names", [])
    NT = core.T["names"]
    errs = []
    for key in ("cast", "props"):
        xs = [str(x) for x in res.get(key) or []]
        errs += [NT["list_dup"].format(key=key, name=x) for x in sorted({x for x in xs if xs.count(x) > 1})]
        errs += [NT["list_decor"].format(key=key, name=x) for x in xs if any(b in x for b in bad if b != "的") or not x.strip()]
    return errs


def c_R12(ep, res):
    import names
    return names.check(ep, res)


def _inputs():
    return (CTX.get("obj") or {}).get("inputs") or {}


def c_R12p(ep, res):
    NT = core.T["names"]
    inp = _inputs()
    ks = [x.get("k") for x in inp.get("images", [])]
    rows = {x.get("k"): x for x in res.get("checks", []) if isinstance(x, dict)}
    errs = [NT["pick_missing"].format(k=k) for k in ks if k not in rows]
    p = res.get("pick")
    if p != 0 and p not in ks:
        errs.append(NT["pick_k"].format(k=p))
    elif p != 0 and any(rows.get(p, {}).get(f) == NT["fail_word"] for f in ("present", "distinct", "no_text", "whole", "style")):
        errs.append(NT["pick_failed"])
    if sorted(x.get("name", "") for x in res.get("contents", []) if isinstance(x, dict)) != sorted(e["name"] for e in inp.get("expect", [])):
        errs.append(NT["pick_names"])
    return errs


def c_R17p(ep, res):
    NT = core.T["names"]
    groups = {g["base"]: g for g in _inputs().get("groups", [])}
    got, errs = set(), []
    for p in res.get("picks", []):
        if not isinstance(p, dict) or p.get("base") not in groups:
            continue
        got.add(p["base"])
        v = next((v for v in groups[p["base"]]["versions"] if v["cid"] == p.get("cid")), None)
        if not v:
            errs.append(NT["r17_cid"].format(base=p["base"], cid=p.get("cid")))
        elif p.get("k") not in [x["k"] for x in v["images"]]:
            errs.append(NT["r17_k"].format(cid=p.get("cid"), k=p.get("k")))
    errs += [NT["r17_missing"].format(base=b) for b in groups if b not in got]
    return errs


def c_RV(ep, res):
    want = [x["n"] for x in _inputs().get("rules", [])]
    got = {x.get("n") for x in res.get("rules", []) if isinstance(x, dict)}
    return [core.T["names"]["rv_missing"].format(n=n) for n in want if n not in got][:5]


STEP_CHECKS = {"R8c": c_R8c, "R12": c_R12, "R12p": c_R12p, "R17p": c_R17p, "RV": c_RV, "R11": c_R11, "R2": c_facts_n, "R4": c_facts_n, "R3": c_verdicts, "R5": c_verdicts, "R8": c_R8, "R9": c_R9, "R10": c_R10, "R17f": c_R17f, "R17c": c_R17c, "R17g": c_R17g,
               "R13a": c_shots, "R13b": c_round, "R13c": c_round, "R13x": c_R13x, "R15": c_R15, "R20": c_R20, "R22f": c_R22f, "R17s": c_R17s, "R17t": c_R17t, "R8s": lambda ep, res: c_R17s(ep, res, "R8s"), "R13t": lambda ep, res: c_R17t(ep, res, "R13t"), "R13m": c_R13m, "R25": c_R25}


def check(ep, rid, text, stem=""):
    errors = []
    try:
        parsed = parse(text)
    except ValueError as e:
        return {"ok": False, "errors": [RC["gate1"].format(err=e)], "parsed": None}
    schema = schema_of(rid)
    if isinstance(parsed, dict) and "result" not in parsed and isinstance(schema, dict) and any(k in parsed for k in schema):
        # 模型照範本的回傳格式回、沒包信封（2026-12-10 EP6 R3：三次都回 {"ep","results"}）：整份當 result，內容一字不動
        parsed = {"request": parsed.get("request", rid), "result": parsed, "questions": parsed.pop("questions", []), "problems": parsed.pop("problems", [])}
    for k in ("request", "result", "questions", "problems"):
        if k not in parsed:
            errors.append(RC["missing"].format(path=k))
    if errors:
        return {"ok": False, "errors": [RC["gate1"].format(err=x) for x in errors], "parsed": parsed}
    if rid and parsed.get("request") not in (rid, None) and not str(parsed.get("request", "")).startswith(rid):
        errors.append(RC["gate1"].format(err=RC["wrong_id"].format(got=parsed.get("request"), want=rid)))
    CTX.clear()
    if stem:   # 這份 request 的物件（第 13 步的輪要用）
        rj = core.req_dir(ep) / f"{stem}_request.json"
        CTX["obj"] = json.loads(rj.read_text()) if rj.exists() else None
    patch = (CTX.get("obj") or {}).get("patch")
    if patch and isinstance(parsed.get("result"), dict):   # 只重寫幾格的重送（2026-12-11）：其他格照上一次的回覆，一字不動
        base = (json.loads((core.req_dir(ep) / f"{patch['base']}_reply.json").read_text()).get("parsed") or {}).get("result") or {}
        new = {s.get("id"): s for s in parsed["result"].get("shots", []) if isinstance(s, dict)}
        miss = [i for i in patch["ids"] if i not in new]
        if miss:
            errors.append(RC["gate3"].format(err=core.T["auto"]["patch_missing"].format(ids="、".join(miss))))
        had = {s.get("id") for s in base.get("shots", []) if isinstance(s, dict)}
        parsed["result"] = {**base, "shots": [new[s.get("id")] if s.get("id") in new and s.get("id") in patch["ids"] else s for s in base.get("shots", [])]
                            + [new[i] for i in patch["ids"] if i in new and i not in had]}   # 上一次沒回的格補在後面（2026-12-17）
    res = parsed.get("result")
    if schema is not None:
        e2 = []
        _match(schema, res, "result", e2)
        errors += [RC["gate2"].format(err=x) for x in e2[:20]]
    fn = STEP_CHECKS.get(rid)
    if fn and isinstance(res, (dict, list)) and not errors:
        try:
            errors += [RC["gate3"].format(err=x) for x in fn(ep, res)[:20]]
        except Exception as e:   # 檢查程式本身壞了也算沒過
            errors.append(RC["gate3"].format(err=f"{type(e).__name__}: {e}"))
    return {"ok": not errors, "errors": errors, "parsed": parsed, "result_file": f"{stem}_reply.json" if stem else None}
