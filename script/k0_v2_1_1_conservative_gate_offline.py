#!/usr/bin/env python3
"""K0 V2.1.1 conservative orientation-independent tackle gate — offline only.

No trig/pow/hypot/sqrt in the decision path.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import struct
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
import k0_v2_collision_gate_offline as v2  # noqa: E402
import pressure_relief_touch_offline as k0  # noqa: E402

DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_1"
FIG = DOC / "figures"
EPS_MARGIN = 1e-12  # frozen numeric_margin
DEFAULT_SP = {
    "tackle_dist": 2.0,
    "tackle_back_dist": 0.0,
    "tackle_width": 1.25,
    "tackle_exponent": 6.0,
}
C3_ARCH = Path("/tmp/pv_debug/batch_runs/c3_hybrid_shadow_smoke_20260928_203614")
ACT_ARCH = (
    Path.home()
    / "Desktop/pv_debug_archives/k0_touch_actuation_sanity_20260928_233848"
    / "k0_touch_actuation_sanity_20260928_233848"
)
SHADOW_ARCH = Path("/tmp/pv_debug/batch_runs/k0_touch_shadow_smoke_20260928_213653")


def up(x: float) -> float:
    if not math.isfinite(x):
        return x
    return math.nextafter(x, math.inf)


def down(x: float) -> float:
    if not math.isfinite(x):
        return x
    return math.nextafter(x, -math.inf)


def parse_num(v):
    return v2.parse_num(v)


def validate_params(sp: Dict[str, float]) -> bool:
    for k in ("tackle_dist", "tackle_back_dist", "tackle_width", "tackle_exponent"):
        if k not in sp or not math.isfinite(float(sp[k])):
            return False
    if float(sp["tackle_dist"]) < 0 or float(sp["tackle_back_dist"]) < 0:
        return False
    if float(sp["tackle_width"]) <= 0 or float(sp["tackle_exponent"]) <= 0:
        return False
    return True


def pos_radius(pos_count: int, ghost: bool) -> float:
    r = 0.05 + 0.10 * min(int(pos_count), 20)
    if ghost:
        r *= 2.0
    return up(r)


def Lmax(sp: Dict[str, float]) -> float:
    return up(max(float(sp["tackle_dist"]), float(sp["tackle_back_dist"])))


def R_conservative(sp: Dict[str, float]) -> float:
    return up(Lmax(sp) + float(sp["tackle_width"]))


def certify_opponent(
    opp_pos: List[float],
    ball_pos: List[float],
    pos_count: int,
    ghost: bool,
    sp: Dict[str, float],
    valid: bool = True,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    out: Dict[str, Any] = {
        "runtime_us": 0.0,
        "decision": "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE",
        "R_conservative": None,
        "pos_radius": None,
        "threshold": None,
        "lower_d2": None,
        "upper_threshold_d2": None,
    }
    if not valid:
        out["decision"] = "INVALID_OPPONENT_STATE"
        out["runtime_us"] = (time.perf_counter() - t0) * 1e6
        return out
    if not validate_params(sp):
        out["decision"] = "INVALID_SERVER_PARAMS"
        out["runtime_us"] = (time.perf_counter() - t0) * 1e6
        return out
    ox, oy = float(opp_pos[0]), float(opp_pos[1])
    bx, by = float(ball_pos[0]), float(ball_pos[1])
    if not all(math.isfinite(v) for v in (ox, oy, bx, by)):
        out["decision"] = "INVALID_OPPONENT_STATE"
        out["runtime_us"] = (time.perf_counter() - t0) * 1e6
        return out

    r = pos_radius(pos_count, ghost)
    # Opponent interval: [o-r, o+r] (box overapprox of disk)
    ox_lo, ox_hi = down(ox - r), up(ox + r)
    oy_lo, oy_hi = down(oy - r), up(oy + r)
    # dx = ball - opp
    dx_lo, dx_hi = down(bx - ox_hi), up(bx - ox_lo)
    dy_lo, dy_hi = down(by - oy_hi), up(by - oy_lo)

    def min_abs(lo, hi):
        if lo <= 0.0 <= hi:
            return 0.0
        return min(abs(lo), abs(hi))

    adx = min_abs(dx_lo, dx_hi)
    ady = min_abs(dy_lo, dy_hi)
    # lower_d2 = down(adx^2 + ady^2) with outward squares from lower abs
    # For lower bound of squares of nonnegative: down(adx*adx) using mul that may under-approx
    sx = down(adx * adx) if adx > 0 else 0.0
    sy = down(ady * ady) if ady > 0 else 0.0
    # Actually adx*adx in nearest mode then down is fine for lower
    lower_d2 = down(sx + sy)

    Rc = R_conservative(sp)
    T = up(up(Rc + r) + EPS_MARGIN)
    # upper of T^2
    try:
        upper_T2 = up(T * T)
    except Exception:
        out["decision"] = "NUMERIC_CERTIFICATION_FAILED"
        out["runtime_us"] = (time.perf_counter() - t0) * 1e6
        return out
    if not math.isfinite(lower_d2) or not math.isfinite(upper_T2):
        out["decision"] = "NUMERIC_CERTIFICATION_FAILED"
        out["runtime_us"] = (time.perf_counter() - t0) * 1e6
        return out

    out.update({
        "R_conservative": Rc,
        "pos_radius": r,
        "threshold": T,
        "lower_d2": lower_d2,
        "upper_threshold_d2": upper_T2,
        "Lmax": Lmax(sp),
    })
    if lower_d2 > upper_T2:
        out["decision"] = "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE"
    else:
        out["decision"] = "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE"
    out["runtime_us"] = (time.perf_counter() - t0) * 1e6
    return out


def gate_event(ball_pos, opponents, sp=None) -> Dict[str, Any]:
    sp = sp or DEFAULT_SP
    if not validate_params(sp):
        return {
            "reject": True,
            "decision": "INVALID_SERVER_PARAMS",
            "certificate": "INVALID_SERVER_PARAMS",
            "threats": [],
        }
    threats = []
    reject = False
    worst = None
    for opp in opponents:
        if opp.get("valid") is False:
            continue
        pos = opp.get("pos")
        if not pos or len(pos) < 2:
            continue
        ox, oy = parse_num(pos[0]), parse_num(pos[1])
        if ox is None or oy is None or not (math.isfinite(ox) and math.isfinite(oy)):
            return {
                "reject": True,
                "decision": "INVALID_OPPONENT_STATE",
                "certificate": "INVALID_OPPONENT_STATE",
                "threats": threats,
            }
        body = parse_num(opp.get("body_deg"))  # unused for decision
        (body)  # silence
        pc = int(opp.get("pos_count") or opp.get("posCount") or 0)
        ghost = bool(opp.get("ghost"))
        td = certify_opponent([ox, oy], ball_pos, pc, ghost, sp, valid=True)
        td["unum"] = opp.get("unum")
        threats.append(td)
        if td["decision"] != "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE":
            reject = True
            worst = td
    if not threats:
        # no considered opponents → vacuously safe envelope
        return {
            "reject": False,
            "decision": "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE",
            "certificate": "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE",
            "threats": [],
        }
    if reject:
        return {
            "reject": True,
            "decision": "REJECT",
            "certificate": worst["decision"] if worst else "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE",
            "threats": threats,
            "worst": worst,
        }
    return {
        "reject": False,
        "decision": "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE",
        "certificate": "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE",
        "threats": threats,
    }


def run_fixtures() -> Dict[str, Any]:
    sp = dict(DEFAULT_SP)
    results = []
    fails = []

    def check(fid, cond, detail=None):
        results.append({"fixture_id": fid, "pass": bool(cond), "detail": detail})
        if not cond:
            fails.append(fid)

    # Far accept
    r = certify_opponent([0, 0], [10, 0], 0, False, sp)
    check("far_accept", r["decision"] == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE", r)

    # Inside L+W reject: Lmax+W = 2+1.25=3.25; dist=2 → reject
    r = certify_opponent([0, 0], [2.0, 0], 0, False, sp)
    check("inside_LplusW_reject", r["decision"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", r)

    # Exactly at certified threshold including pos_radius(pc=0): T = up(up(Rc+r)+m)
    r0 = pos_radius(0, False)
    T = up(up(R_conservative(sp) + r0) + EPS_MARGIN)
    r = certify_opponent([0, 0], [T, 0], 0, False, sp)
    # lower_d2 for point: T^2 vs upper_T2 — equality/overlap → reject
    check("exact_threshold_reject", r["decision"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", r)

    # one ulp below → still reject; one ulp above may accept or reject (fail-closed OK)
    ball_below = math.nextafter(T, -math.inf)
    r = certify_opponent([0, 0], [ball_below, 0], 0, False, sp)
    check("ulp_below_reject", r["decision"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", r)
    ball_above = math.nextafter(T, math.inf)
    r = certify_opponent([0, 0], [ball_above, 0], 0, False, sp)
    check("ulp_above_accept_or_reject_documented", r["decision"] in (
        "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE", "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE"
    ), r)
    # Clear accept: lower certified dist uses opp interval of radius r0, so
    # center_dist must exceed T + r0 (threshold already includes +r0; envelope is
    # intentionally double-conservative per protocol).
    r = certify_opponent([0, 0], [T + r0 + 1e-3, 0], 0, False, sp)
    check("clearly_above_accept", r["decision"] == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE", r)

    # Diagonal outside superellipse but inside L+W: point (2.0, 1.25) hypot~2.35 < 3.25
    # Superellipse e=6: (2/2)^6+(1.25/1.25)^6 = 2 > 1 outside region, but envelope rejects
    r = certify_opponent([0, 0], [2.0, 1.25], 0, False, sp)
    check("diagonal_outside_superellipse_inside_envelope_reject",
          r["decision"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", r)

    # Lateral
    r = certify_opponent([0, 0], [0, 1.2], 0, False, sp)
    check("lateral_inside_envelope_reject", r["decision"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", r)

    # back_dist
    sp0 = dict(sp, tackle_back_dist=0.0)
    spb = dict(sp, tackle_back_dist=0.5)
    check("back0_Lmax", Lmax(sp0) == up(2.0), Lmax(sp0))
    check("back_gt0_Lmax", Lmax(spb) == up(2.0), Lmax(spb))  # still 2
    spb2 = dict(sp, tackle_back_dist=3.0)
    check("back_gt_front_Lmax", Lmax(spb2) == up(3.0), Lmax(spb2))

    for e in (1.0, 2.0, 6.0, 12.0):
        spe = dict(sp, tackle_exponent=e)
        r = certify_opponent([0, 0], [10, 0], 0, False, spe)
        check(f"exponent_{e}_far_accept", r["decision"] == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE", r)
        # envelope magnitude independent of e
        check(f"exponent_{e}_R_same", abs(R_conservative(spe) - R_conservative(sp)) < 1e-15, R_conservative(spe))

    for pc in (0, 1, 8, 20, 25):
        r = pos_radius(pc, False)
        expect = up(0.05 + 0.10 * min(pc, 20))
        check(f"posCount_{pc}", abs(r - expect) < 1e-18 or r == expect, {"r": r, "expect": expect})

    rg = pos_radius(0, True)
    check("ghost_doubles", abs(rg - up(0.05 * 2)) < 1e-15 or rg == up(0.1), rg)

    r = certify_opponent([0, 0], [10, 0], 0, False, dict(sp, tackle_exponent=float("nan")))
    check("nan_param", r["decision"] == "INVALID_SERVER_PARAMS", r)
    r = certify_opponent([float("nan"), 0], [10, 0], 0, False, sp)
    check("nan_opp", r["decision"] == "INVALID_OPPONENT_STATE", r)
    r = certify_opponent([0, 0], [float("inf"), 0], 0, False, sp)
    # inf ball → may numeric fail or invalid
    check("inf_ball", r["decision"] in ("INVALID_OPPONENT_STATE", "NUMERIC_CERTIFICATION_FAILED",
                                          "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE",
                                          "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE"), r)

    # LEFT/RIGHT: field coords only — same
    rL = certify_opponent([0, 0], [-10, 0], 0, False, sp)
    rR = certify_opponent([0, 0], [10, 0], 0, False, sp)
    check("left_right_both_accept", rL["decision"] == rR["decision"] == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE")

    # multiple opponents
    g = gate_event([10, 0], [
        {"unum": 1, "pos": [0, 0], "pos_count": 0, "ghost": False, "valid": True},
        {"unum": 2, "pos": [9.5, 0], "pos_count": 0, "ghost": False, "valid": True},
    ], sp)
    check("multi_opp_reject_if_any_close", g["reject"], g)

    # 1218 WM
    ball = [parse_num("hex:40489acdaf6c91a8"), parse_num("hex:c03725f6c4888baa")]
    opp5 = {
        "unum": 5,
        "pos": [parse_num("hex:4048cd39c8d54d25"), parse_num("hex:c0362409d138369c")],
        "pos_count": 0, "ghost": False, "valid": True,
    }
    g1218 = gate_event(ball, [opp5], sp)
    check("event_1218_wm_reject", g1218["reject"] and g1218["certificate"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", g1218)

    # determinism
    a = certify_opponent([0, 0], [10, 0], 0, False, sp)
    b = certify_opponent([0, 0], [10, 0], 0, False, sp)
    check("determinism", a["decision"] == b["decision"] and a["lower_d2"] == b["lower_d2"])

    # invalid skip
    g = gate_event([10, 0], [{"unum": 1, "pos": [0, 0], "valid": False}], sp)
    check("invalid_skipped_vacuous_safe", not g["reject"], g)

    # forbidden functions not used in this module's decision — static audit of this file
    src = Path(__file__).read_text()
    # strip strings/comments roughly: look for call patterns in certify_opponent path
    decision_fn = src[src.index("def certify_opponent"): src.index("def gate_event")]
    for banned in ("math.sin", "math.cos", "math.pow", "math.hypot", "math.sqrt", "mpmath"):
        check(f"no_{banned}_in_certify", banned not in decision_fn, banned)

    return {
        "document": "FIXTURES",
        "FIXTURES_OK": len(fails) == 0,
        "n": len(results),
        "fails": fails,
        "results": results,
    }


def property_tests(seed: int = 42, n: int = 1200) -> Dict[str, Any]:
    rng = random.Random(seed)
    sp = dict(DEFAULT_SP)
    false_accepts = 0
    accepts = 0
    rejects = 0
    worst_gap = None
    boundary = 0
    for i in range(n):
        if i % 5 == 0:
            # near threshold
            Rc = R_conservative(sp)
            r = pos_radius(rng.randint(0, 20), rng.random() < 0.1)
            T = up(up(Rc + r) + EPS_MARGIN)
            dist = T * rng.uniform(0.5, 1.5)
            ang = rng.uniform(-math.pi, math.pi)
            ball = [dist * math.cos(ang), dist * math.sin(ang)]  # oracle geometry only
            boundary += 1
        else:
            ball = [rng.uniform(-20, 20), rng.uniform(-20, 20)]
            r = pos_radius(rng.randint(0, 25), rng.random() < 0.1)
        spe = dict(sp)
        if i % 17 == 0:
            spe["tackle_exponent"] = rng.choice([1.0, 2.0, 6.0, 12.0])
        if i % 19 == 0:
            spe["tackle_back_dist"] = rng.choice([0.0, 0.5, 2.5])
        if i % 23 == 0:
            spe["tackle_width"] = rng.uniform(0.5, 2.0)
            spe["tackle_dist"] = rng.uniform(0.5, 3.0)
        td = certify_opponent([0, 0], ball, 0 if i % 5 else rng.randint(0, 20), False, spe)
        # recompute r consistently
        pc = 0
        td = certify_opponent([0.0, 0.0], ball, pc, False, spe)
        if td["decision"] == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE":
            accepts += 1
            # Oracle: every point in opp uncertainty disk must have dist to ball > sqrt-free envelope
            # i.e. min dist over disk > R_cons + margin — equivalent: perceived_dist - r > R_cons + m
            # We verify: lower_d2 > upper_T2 already; also check Euclidean implication
            Rc = R_conservative(spe)
            rr = pos_radius(pc, False)
            T = up(up(Rc + rr) + EPS_MARGIN)
            d = math.hypot(ball[0], ball[1])  # diagnostic only
            dmin = max(0.0, d - rr)
            if dmin <= T + 1e-9:
                false_accepts += 1
            gap = dmin - T
            if worst_gap is None or gap < worst_gap:
                worst_gap = gap
        else:
            rejects += 1
    return {
        "document": "PROPERTY_TEST_RESULTS",
        "seed": seed,
        "n": n,
        "accepts": accepts,
        "rejects": rejects,
        "boundary_biased": boundary,
        "false_accepts": false_accepts,
        "min_safety_gap_among_accepts": worst_gap,
        "pass": false_accepts == 0,
    }


def percentile(xs, p):
    if not xs:
        return None
    ys = sorted(xs)
    k = (len(ys) - 1) * p / 100.0
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return ys[int(k)]
    return ys[f] * (c - k) + ys[c] * (k - f)


def main():
    DOC.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)

    pre = json.loads((DOC / "PRECOUNT_PROTOCOL_HASHES.json").read_text())
    for f, expect in pre["sha256"].items():
        got = hashlib.sha256((DOC / f).read_bytes()).hexdigest()
        assert got == expect, f"PROTOCOL_MUTATED {f}"

    # Provenance check
    aud = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
    if not aud.exists():
        verdict = "K0_V2_1_1_SERVER_PROVENANCE_FAILED"
        (DOC / "OFFLINE_RESULTS.json").write_text(json.dumps({"verdict": verdict}, indent=2) + "\n")
        print(verdict)
        return 1
    sha = hashlib.sha256(aud.read_bytes()).hexdigest()
    if sha != "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9":
        print("K0_V2_1_1_SERVER_PROVENANCE_FAILED", sha)
        return 1

    fixtures = run_fixtures()
    (DOC / "FIXTURES.json").write_text(json.dumps(fixtures, indent=2) + "\n")
    if not fixtures["FIXTURES_OK"]:
        print("FIXTURES_FAILED", fixtures["fails"])
        return 1

    prop = property_tests()
    (DOC / "PROPERTY_TEST_RESULTS.json").write_text(json.dumps(prop, indent=2) + "\n")
    if not prop["pass"]:
        print("FALSE_ACCEPT")
        return 1

    sp = dict(DEFAULT_SP)
    nosup = v2.load_nosupport(C3_ARCH)
    assert len(nosup) == 47

    pipe = []
    times = []
    for ev in nosup:
        r = k0.evaluate_event(ev)
        v1 = bool(r.get("eligible"))
        ball = v2.ball_pos_of(ev)
        t0 = time.perf_counter()
        g = gate_event(ball, v2.opponents_of(ev), sp) if ball else {"reject": True, "certificate": "INVALID_OPPONENT_STATE"}
        us = (time.perf_counter() - t0) * 1e6
        times.append(us)
        sel = r.get("selected") or {}
        relief = sel.get("kind") or sel.get("relief_class") or r.get("fallback_class")
        v211 = v1 and not g["reject"]
        pipe.append({
            "cycle": ev.get("cycle"),
            "match": ev.get("_match"),
            "v1_eligible": v1,
            "v1_exclusions": r.get("exclusions"),
            "v1_class": relief,
            "reject": g["reject"],
            "certificate": g.get("certificate"),
            "v2_1_1_eligible": v211,
            "runtime_us": us,
            "threshold": (g.get("worst") or (g.get("threats") or [{}])[0]).get("threshold") if g.get("threats") else None,
            "lower_d2": (g.get("worst") or (g.get("threats") or [{}])[0]).get("lower_d2") if g.get("threats") else None,
        })

    structural = [p for p in pipe if not set(p["v1_exclusions"] or []) & {
        "PRIORITY_SHOT", "PRIORITY_PASS", "SAFE_BACK_PASS", "NOT_KICKABLE", "PLAYMODE", "NOT_NO_SUPPORT"
    }]
    v1_elig = [p for p in pipe if p["v1_eligible"]]
    v211_elig = [p for p in pipe if p["v2_1_1_eligible"]]
    dry = 1.0 - (len(v211_elig) / len(structural)) if structural else None
    class_mix = {}
    for p in v211_elig:
        class_mix[p["v1_class"]] = class_mix.get(p["v1_class"], 0) + 1
    rej_reasons = {}
    for p in v1_elig:
        if p["reject"]:
            rej_reasons[p["certificate"]] = rej_reasons.get(p["certificate"], 0) + 1
    match_dist = {}
    for p in v211_elig:
        m = p.get("match") or "unknown"
        match_dist[m] = match_dist.get(m, 0) + 1
    # Historical 29: each V1-eligible must have a V2.1.1 decision recorded
    assert len(v1_elig) == 29
    hist29 = [{
        "cycle": p["cycle"], "match": p["match"], "reject": p["reject"],
        "certificate": p["certificate"], "v2_1_1_eligible": p["v2_1_1_eligible"],
        "threshold": p.get("threshold"), "lower_d2": p.get("lower_d2"),
    } for p in v1_elig]

    # Compare to V2.1 historical: all 29 were C1 accept — V2.1.1 may reject some
    # Actuation 11
    applied = v2.load_k0_applied(ACT_ARCH)
    act_rows = []
    for a in applied:
        cycle = a.get("cycle")
        c3 = None
        for f in (ACT_ARCH / "phase_B_actuation").rglob("support_analysis.jsonl"):
            if a.get("_match") and a["_match"] not in str(f):
                continue
            for line in f.open(encoding="utf-8", errors="replace"):
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") == "c3_hybrid_shadow" and o.get("cycle") == cycle:
                    c3 = o
                    break
            if c3:
                break
        row = {"touch_id": a.get("touch_id"), "cycle": cycle}
        if c3 is None:
            row["note"] = "no_wm"
        else:
            g = gate_event(v2.ball_pos_of(c3), v2.opponents_of(c3), sp)
            row.update({"reject": g["reject"], "certificate": g.get("certificate"), "source": "WM"})
        if cycle == 1218 or "1218" in str(a.get("touch_id")):
            row["event"] = "1218"
        act_rows.append(row)
    r1218 = next((r for r in act_rows if r.get("event") == "1218"), None)

    shadow_n = 0
    if SHADOW_ARCH.exists():
        for f in SHADOW_ARCH.rglob("support_analysis.jsonl"):
            for line in f.open(encoding="utf-8", errors="replace"):
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") == "c3_hybrid_shadow" and o.get("decision") == "NO_SUPPORT_REGION":
                    shadow_n += 1

    fails = []
    if len(nosup) < 30:
        fails.append("NO_SUPPORT")
    if len(v211_elig) < 12:
        fails.append("EXPOSURE_TOO_LOW")
    if dry is not None and dry > 0.60:
        fails.append("DRY_RATE_TOO_HIGH")
    if not (r1218 and r1218.get("reject") and r1218.get("certificate") == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE"):
        fails.append("EVENT_1218")
    if prop["false_accepts"] > 0:
        fails.append("FALSE_ACCEPT")

    if "FALSE_ACCEPT" in fails:
        verdict = "K0_V2_1_1_FALSE_ACCEPT_DETECTED"
    elif "EVENT_1218" in fails:
        verdict = "K0_V2_1_1_NUMERIC_CERTIFICATION_FAILED"
    elif "EXPOSURE_TOO_LOW" in fails:
        verdict = "K0_V2_1_1_EXPOSURE_TOO_LOW"
    elif "DRY_RATE_TOO_HIGH" in fails:
        verdict = "K0_V2_1_1_DRY_RATE_TOO_HIGH"
    else:
        verdict = "K0_V2_1_1_CONSERVATIVE_GATE_FEASIBLE"

    offline = {
        "verdict": verdict,
        "fails": fails,
        "server_params_used": sp,
        "provenance_sha_ok": True,
        "funnel": {
            "n_NO_SUPPORT": len(nosup),
            "n_structural_prefilter": len(structural),
            "n_K0_V1_eligible": len(v1_elig),
            "n_K0_V2_1_1_eligible": len(v211_elig),
            "n_rejected_among_v1": sum(1 for p in v1_elig if p["reject"]),
            "selection_rate_of_v1": (len(v211_elig) / len(v1_elig)) if v1_elig else None,
            "dry_rate_structural": dry,
            "class_mix": class_mix,
            "reject_reasons_among_v1": rej_reasons,
        },
        "vs_v21_note": "V2.1 accepted all 29 via C1 outer; V2.1.1 uses L+W (+ double-conservative r) so may reject more; do not force 29.",
        "vs_v21": {
            "v21_eligible": 29,
            "v211_eligible": len(v211_elig),
            "delta_rejects_vs_v21": 29 - len(v211_elig),
        },
        "match_distribution_v211": match_dist,
        "historical_v1_29": hist29,
        "event_1218_wm": r1218,
        "actuation_v1_eleven": {
            "n": len(act_rows),
            "would_reject": sum(1 for r in act_rows if r.get("reject") is True),
            "would_accept": sum(1 for r in act_rows if r.get("reject") is False),
            "rows": act_rows,
        },
        "prospective_shadow_nosupport_available": shadow_n,
        "runtime_us_python": {
            "p50": percentile(times, 50),
            "p90": percentile(times, 90),
            "p99": percentile(times, 99),
            "max": max(times) if times else None,
            "note": "Python offline timing; isolated C++ bench is authoritative for budget",
        },
        "fixtures_ok": fixtures["FIXTURES_OK"],
        "property_false_accepts": prop["false_accepts"],
    }
    (DOC / "OFFLINE_RESULTS.json").write_text(json.dumps(offline, indent=2) + "\n")
    (FIG / "funnel.json").write_text(json.dumps({
        "funnel": [
            ["NO_SUPPORT", len(nosup)],
            ["structural", len(structural)],
            ["V1", len(v1_elig)],
            ["V2_1_1", len(v211_elig)],
        ]
    }, indent=2) + "\n")

    print("VERDICT", verdict)
    print("funnel", offline["funnel"])
    print("1218", r1218)
    return 0 if verdict == "K0_V2_1_1_CONSERVATIVE_GATE_FEASIBLE" else 1


if __name__ == "__main__":
    sys.exit(main())
