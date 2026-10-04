#!/usr/bin/env python3
"""K0 V2.1.2 opponent-contract fail-closed gate — offline only.

Preserves V2.1.1 geometry (L+W, double-conservative r, squared compare).
Sole normative change: evaluated_valid_opponent_count == 0 → NO_VALID_OPPONENT.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
import k0_v2_collision_gate_offline as v2  # noqa: E402
import pressure_relief_touch_offline as k0  # noqa: E402

DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2"
FIG = DOC / "figures"
EPS_MARGIN = 1e-12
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

# Priority: lower index = higher priority (wins aggregation)
PRIORITY = [
    "INVALID_SERVER_PARAMS",
    "INVALID_OPPONENT_STATE",
    "NUMERIC_CERTIFICATION_FAILED",
    "NO_VALID_OPPONENT",
    "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE",
    "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE",
]
PRIO_IDX = {c: i for i, c in enumerate(PRIORITY)}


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
) -> Dict[str, Any]:
    """Certify one already-selected valid finite opponent. Params assumed validated."""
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
    ox, oy = float(opp_pos[0]), float(opp_pos[1])
    bx, by = float(ball_pos[0]), float(ball_pos[1])
    if not all(math.isfinite(v) for v in (ox, oy, bx, by)):
        out["decision"] = "INVALID_OPPONENT_STATE"
        out["runtime_us"] = (time.perf_counter() - t0) * 1e6
        return out

    r = pos_radius(pos_count, ghost)
    ox_lo, ox_hi = down(ox - r), up(ox + r)
    oy_lo, oy_hi = down(oy - r), up(oy + r)
    dx_lo, dx_hi = down(bx - ox_hi), up(bx - ox_lo)
    dy_lo, dy_hi = down(by - oy_hi), up(by - oy_lo)

    def min_abs(lo, hi):
        if lo <= 0.0 <= hi:
            return 0.0
        return min(abs(lo), abs(hi))

    adx = min_abs(dx_lo, dx_hi)
    ady = min_abs(dy_lo, dy_hi)
    sx = down(adx * adx) if adx > 0 else 0.0
    sy = down(ady * ady) if ady > 0 else 0.0
    lower_d2 = down(sx + sy)

    Rc = R_conservative(sp)
    T = up(up(Rc + r) + EPS_MARGIN)
    upper_T2 = up(T * T)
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


def _norm_unum(u) -> int:
    try:
        return int(u) if u is not None else 10**9
    except Exception:
        return 10**9


def gate_event(ball_pos, opponents, sp=None) -> Dict[str, Any]:
    """Aggregate gate with V2.1.2 opponent contract + deterministic priority."""
    sp = sp or DEFAULT_SP
    if not validate_params(sp):
        return {
            "reject": True,
            "decision": "REJECT",
            "certificate": "INVALID_SERVER_PARAMS",
            "evaluated_valid_opponent_count": 0,
            "threats": [],
            "limiting_opponent_unum": None,
        }

    # Normalize by unum ascending for deterministic diagnostics
    ordered = sorted(list(opponents or []), key=lambda o: (_norm_unum(o.get("unum")),))

    threats = []
    evaluated = 0
    best_code = None  # highest priority (lowest index) among issues / outcomes
    best_unum = None
    best_detail = None

    def consider(code: str, unum, detail=None):
        nonlocal best_code, best_unum, best_detail
        idx = PRIO_IDX[code]
        if best_code is None or idx < PRIO_IDX[best_code]:
            best_code = code
            best_unum = unum
            best_detail = detail
        elif best_code is not None and idx == PRIO_IDX[best_code]:
            # tie-break: smaller unum
            if _norm_unum(unum) < _norm_unum(best_unum):
                best_unum = unum
                best_detail = detail

    bx, by = float(ball_pos[0]), float(ball_pos[1])
    if not (math.isfinite(bx) and math.isfinite(by)):
        return {
            "reject": True,
            "decision": "REJECT",
            "certificate": "INVALID_OPPONENT_STATE",
            "evaluated_valid_opponent_count": 0,
            "threats": [],
            "limiting_opponent_unum": None,
        }

    for opp in ordered:
        if opp.get("valid") is False:
            continue
        pos = opp.get("pos")
        if not pos or len(pos) < 2:
            # No usable pose among a non-false entry: treat as skip if explicitly
            # missing; if valid=True implied without pos → invalid state.
            if opp.get("valid") is True:
                consider("INVALID_OPPONENT_STATE", opp.get("unum"))
            continue
        ox, oy = parse_num(pos[0]), parse_num(pos[1])
        if ox is None or oy is None or not (math.isfinite(ox) and math.isfinite(oy)):
            # valid=true (or unspecified defaulting to considered) with nonfinite
            consider("INVALID_OPPONENT_STATE", opp.get("unum"))
            continue

        # Default valid=True when key absent (historical dumps)
        if opp.get("valid") is False:
            continue

        pc = int(opp.get("pos_count") or opp.get("posCount") or 0)
        ghost = bool(opp.get("ghost"))
        td = certify_opponent([ox, oy], [bx, by], pc, ghost, sp)
        td["unum"] = opp.get("unum")
        td["ghost"] = ghost
        threats.append(td)
        evaluated += 1
        consider(td["decision"], opp.get("unum"), td)

    if evaluated == 0 and best_code is None:
        # Empty considered set (no valid entries, or only valid=false)
        consider("NO_VALID_OPPONENT", None)
    elif evaluated == 0 and best_code == "INVALID_OPPONENT_STATE":
        pass  # priority already INVALID_OPPONENT_STATE
    elif evaluated == 0:
        consider("NO_VALID_OPPONENT", None)

    # If we evaluated some and only saw SAFE, best_code is SAFE
    if best_code is None:
        best_code = "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE"

    # If evaluated==0 and somehow only SAFE was set — force NO_VALID
    if evaluated == 0 and best_code == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE":
        best_code = "NO_VALID_OPPONENT"

    reject = best_code != "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE"
    return {
        "reject": reject,
        "decision": "REJECT" if reject else "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE",
        "certificate": best_code,
        "evaluated_valid_opponent_count": evaluated,
        "threats": threats,
        "limiting_opponent_unum": best_unum,
        "worst": best_detail,
    }


def run_fixtures() -> Dict[str, Any]:
    sp = dict(DEFAULT_SP)
    results = []
    fails = []

    def check(fid, cond, detail=None):
        results.append({"fixture_id": fid, "pass": bool(cond), "detail": detail})
        if not cond:
            fails.append(fid)

    # --- contract fixtures ---
    g = gate_event([10, 0], [], sp)
    check("empty_list_NO_VALID", g["certificate"] == "NO_VALID_OPPONENT" and g["reject"], g)

    g = gate_event([10, 0], [{"unum": 1, "pos": [0, 0], "valid": False}], sp)
    check("only_invalid_NO_VALID", g["certificate"] == "NO_VALID_OPPONENT" and g["reject"], g)

    g = gate_event([10, 0], [
        {"unum": 1, "pos": [0, 0], "valid": False},
        {"unum": 2, "pos": [1, 0], "valid": False},
        {"unum": 3, "pos": [2, 0], "valid": False},
    ], sp)
    check("multi_invalid_NO_VALID", g["certificate"] == "NO_VALID_OPPONENT", g)

    g = gate_event([10, 0], [
        {"unum": 5, "pos": [0, 0], "pos_count": 0, "ghost": True, "valid": True},
    ], sp)
    check("ghost_far_may_accept",
          g["certificate"] == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE"
          and g["evaluated_valid_opponent_count"] == 1, g)

    g = gate_event([2.0, 0], [
        {"unum": 5, "pos": [0, 0], "pos_count": 0, "ghost": True, "valid": True},
    ], sp)
    check("ghost_near_envelope_reject",
          g["certificate"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE"
          and g["evaluated_valid_opponent_count"] == 1, g)

    g = gate_event([10, 0], [
        {"unum": 2, "pos": [0, 0], "pos_count": 0, "ghost": False, "valid": True},
    ], sp)
    check("normal_far_accept", g["certificate"] == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE", g)

    g = gate_event([2.0, 0], [
        {"unum": 2, "pos": [0, 0], "pos_count": 0, "ghost": False, "valid": True},
    ], sp)
    check("normal_near_reject", g["certificate"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", g)

    g = gate_event([10, 0], [
        {"unum": 1, "pos": [0, 0], "valid": False},
        {"unum": 8, "pos": [0, 0], "pos_count": 0, "ghost": False, "valid": True},
    ], sp)
    check("invalids_plus_far_accept", g["certificate"] == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE"
          and g["evaluated_valid_opponent_count"] == 1, g)

    g = gate_event([2.0, 0], [
        {"unum": 1, "pos": [0, 0], "valid": False},
        {"unum": 8, "pos": [0, 0], "pos_count": 0, "ghost": False, "valid": True},
    ], sp)
    check("invalids_plus_near_reject", g["certificate"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", g)

    g = gate_event([10, 0], [
        {"unum": 4, "pos": [float("nan"), 0], "valid": True},
    ], sp)
    check("nan_INVALID_OPPONENT", g["certificate"] == "INVALID_OPPONENT_STATE", g)

    g = gate_event([10, 0], [], dict(sp, tackle_exponent=float("nan")))
    check("empty_plus_bad_params_INVALID_SERVER",
          g["certificate"] == "INVALID_SERVER_PARAMS", g)

    # threshold / geometry from V2.1.1
    r0 = pos_radius(0, False)
    T = up(up(R_conservative(sp) + r0) + EPS_MARGIN)
    r = certify_opponent([0, 0], [T, 0], 0, False, sp)
    check("exact_threshold_reject", r["decision"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", r)
    r = certify_opponent([0, 0], [math.nextafter(T, -math.inf), 0], 0, False, sp)
    check("ulp_below_reject", r["decision"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", r)
    r = certify_opponent([0, 0], [T + r0 + 1e-3, 0], 0, False, sp)
    check("clearly_above_accept", r["decision"] == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE", r)

    r = certify_opponent([0, 0], [2.0, 1.25], 0, False, sp)
    check("diagonal_outside_superellipse_inside_envelope_reject",
          r["decision"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", r)

    for e in (1.0, 2.0, 6.0, 12.0):
        spe = dict(sp, tackle_exponent=e)
        check(f"exponent_{e}_R_same", abs(R_conservative(spe) - R_conservative(sp)) < 1e-15)

    # permutation
    opps_a = [
        {"unum": 9, "pos": [9.5, 0], "valid": True, "pos_count": 0},
        {"unum": 1, "pos": [0, 0], "valid": True, "pos_count": 0},
        {"unum": 5, "pos": [0, 0], "valid": False},
    ]
    opps_b = list(reversed(opps_a))
    ga = gate_event([10, 0], opps_a, sp)
    gb = gate_event([10, 0], opps_b, sp)
    check("permutation_same_decision",
          ga["certificate"] == gb["certificate"]
          and ga["limiting_opponent_unum"] == gb["limiting_opponent_unum"]
          and ga["reject"] == gb["reject"],
          {"a": ga, "b": gb})

    # 1218
    ball = [parse_num("hex:40489acdaf6c91a8"), parse_num("hex:c03725f6c4888baa")]
    opp5 = {
        "unum": 5,
        "pos": [parse_num("hex:4048cd39c8d54d25"), parse_num("hex:c0362409d138369c")],
        "pos_count": 0, "ghost": False, "valid": True,
    }
    g1218 = gate_event(ball, [opp5], sp)
    check("event_1218_wm_reject",
          g1218["reject"] and g1218["certificate"] == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE", g1218)

    gL = gate_event([-10, 0], [{"unum": 1, "pos": [0, 0], "valid": True, "pos_count": 0}], sp)
    gR = gate_event([10, 0], [{"unum": 1, "pos": [0, 0], "valid": True, "pos_count": 0}], sp)
    check("left_right_same", gL["certificate"] == gR["certificate"])

    a = gate_event([10, 0], [{"unum": 1, "pos": [0, 0], "valid": True}], sp)
    b = gate_event([10, 0], [{"unum": 1, "pos": [0, 0], "valid": True}], sp)
    check("determinism", a["certificate"] == b["certificate"]
          and a["evaluated_valid_opponent_count"] == b["evaluated_valid_opponent_count"])

    # empty never SAFE
    check("empty_never_safe",
          gate_event([99, 0], [], sp)["certificate"] != "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE")

    # no banned in certify
    src = Path(__file__).read_text()
    decision_fn = src[src.index("def certify_opponent"): src.index("def _norm_unum")]
    for banned in ("math.sin", "math.cos", "math.pow", "math.hypot", "math.sqrt"):
        check(f"no_{banned}_in_certify", banned not in decision_fn)

    return {
        "document": "FIXTURES",
        "FIXTURES_OK": len(fails) == 0,
        "n": len(results),
        "fails": fails,
        "results": results,
    }


def property_tests(seed: int = 42, n: int = 2000) -> Dict[str, Any]:
    rng = random.Random(seed)
    sp = dict(DEFAULT_SP)
    false_accepts = 0
    empty_safe = 0
    perm_mismatch = 0
    accepts = rejects = 0
    empty_cases = 0
    only_invalid = 0
    only_ghost = 0

    for i in range(n):
        mode = rng.random()
        ball = [rng.uniform(-20, 20), rng.uniform(-20, 20)]
        if i % 5 == 0:
            Rc = R_conservative(sp)
            r = pos_radius(rng.randint(0, 20), False)
            T = up(up(Rc + r) + EPS_MARGIN)
            dist = T * rng.uniform(0.5, 1.5)
            ang = rng.uniform(-math.pi, math.pi)
            ball = [dist * math.cos(ang), dist * math.sin(ang)]  # geometry oracle only

        spe = dict(sp)
        if i % 29 == 0:
            spe["tackle_exponent"] = float("nan")
        elif i % 17 == 0:
            spe["tackle_back_dist"] = rng.choice([0.0, 0.5, 2.5])
            spe["tackle_width"] = rng.uniform(0.5, 2.0)

        opps: List[Dict[str, Any]] = []
        if mode < 0.12:
            # empty
            empty_cases += 1
        elif mode < 0.22:
            only_invalid += 1
            for k in range(rng.randint(1, 5)):
                opps.append({"unum": k + 1, "pos": [rng.uniform(-5, 5), 0], "valid": False})
        elif mode < 0.35:
            only_ghost += 1
            for k in range(rng.randint(1, 4)):
                opps.append({
                    "unum": k + 1,
                    "pos": [rng.uniform(-15, 15), rng.uniform(-15, 15)],
                    "valid": True, "ghost": True, "pos_count": rng.randint(0, 25),
                })
        else:
            for k in range(rng.randint(0, 8)):
                kind = rng.random()
                if kind < 0.2:
                    opps.append({"unum": k + 1, "pos": [0, 0], "valid": False})
                elif kind < 0.35:
                    opps.append({
                        "unum": k + 1,
                        "pos": [float("nan"), 0] if rng.random() < 0.5 else [0, float("inf")],
                        "valid": True,
                    })
                elif kind < 0.5:
                    opps.append({
                        "unum": k + 1,
                        "pos": [rng.uniform(-15, 15), rng.uniform(-15, 15)],
                        "valid": True, "ghost": True, "pos_count": rng.randint(0, 25),
                    })
                else:
                    opps.append({
                        "unum": k + 1,
                        "pos": [rng.uniform(-15, 15), rng.uniform(-15, 15)],
                        "valid": True, "ghost": False, "pos_count": rng.randint(0, 25),
                    })

        g = gate_event(ball, opps, spe)
        if g["certificate"] == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE":
            accepts += 1
            if g["evaluated_valid_opponent_count"] == 0:
                empty_safe += 1
                false_accepts += 1
            # geometric implication under frozen WM uncertainty (oracle diagnostic)
            for td in g.get("threats") or []:
                if td.get("decision") != "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE":
                    false_accepts += 1
        else:
            rejects += 1

        if len(opps) >= 2 and validate_params(spe):
            shuffled = list(opps)
            rng.shuffle(shuffled)
            g2 = gate_event(ball, shuffled, spe)
            if (g["certificate"] != g2["certificate"]
                    or g["limiting_opponent_unum"] != g2["limiting_opponent_unum"]
                    or g["evaluated_valid_opponent_count"] != g2["evaluated_valid_opponent_count"]):
                perm_mismatch += 1

    return {
        "document": "PROPERTY_TEST_RESULTS",
        "seed": seed,
        "n": n,
        "accepts": accepts,
        "rejects": rejects,
        "empty_cases_generated": empty_cases,
        "only_invalid_generated": only_invalid,
        "only_ghost_generated": only_ghost,
        "false_accepts": false_accepts,
        "empty_set_safe_accepts": empty_safe,
        "permutation_decision_mismatches": perm_mismatch,
        "certified_safe_meaning": (
            "Geometric and numeric certification conditioned on the frozen "
            "WorldModel uncertainty model."
        ),
        "pass": false_accepts == 0 and empty_safe == 0 and perm_mismatch == 0,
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

    aud = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
    if not aud.exists():
        print("K0_V2_1_2_SERVER_PROVENANCE_FAILED")
        return 1
    sha = hashlib.sha256(aud.read_bytes()).hexdigest()
    if sha != "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9":
        print("K0_V2_1_2_SERVER_PROVENANCE_FAILED", sha)
        return 1

    # Confirm V2.1.1 frozen untouched
    d211 = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_1"
    pre211 = json.loads((d211 / "PRECOUNT_PROTOCOL_HASHES.json").read_text())
    for f, expect in pre211["sha256"].items():
        got = hashlib.sha256((d211 / f).read_bytes()).hexdigest()
        assert got == expect, f"V211_MUTATED {f}"

    fixtures = run_fixtures()
    (DOC / "FIXTURES.json").write_text(json.dumps(fixtures, indent=2) + "\n")
    if not fixtures["FIXTURES_OK"]:
        print("FIXTURES_FAILED", fixtures["fails"])
        return 1

    prop = property_tests()
    (DOC / "PROPERTY_TEST_RESULTS.json").write_text(json.dumps(prop, indent=2) + "\n")
    if prop["empty_set_safe_accepts"] > 0:
        print("K0_V2_1_2_EMPTY_SET_FALSE_ACCEPT")
        return 1
    if not prop["pass"]:
        print("PROPERTY_FAIL", prop)
        return 1

    sp = dict(DEFAULT_SP)
    nosup = v2.load_nosupport(C3_ARCH)
    assert len(nosup) == 47

    pipe = []
    eval_counts = []
    for ev in nosup:
        r = k0.evaluate_event(ev)
        v1 = bool(r.get("eligible"))
        ball = v2.ball_pos_of(ev)
        g = gate_event(ball, v2.opponents_of(ev), sp) if ball else {
            "reject": True, "certificate": "INVALID_OPPONENT_STATE",
            "evaluated_valid_opponent_count": 0,
        }
        sel = r.get("selected") or {}
        relief = sel.get("kind") or sel.get("relief_class") or r.get("fallback_class")
        v212 = v1 and not g["reject"]
        n_eval = g.get("evaluated_valid_opponent_count", 0)
        if v1:
            eval_counts.append(n_eval)
        pipe.append({
            "cycle": ev.get("cycle"),
            "match": ev.get("_match"),
            "v1_eligible": v1,
            "v1_exclusions": r.get("exclusions"),
            "v1_class": relief,
            "reject": g["reject"],
            "certificate": g.get("certificate"),
            "evaluated_valid_opponent_count": n_eval,
            "v2_1_2_eligible": v212,
            "limiting_opponent_unum": g.get("limiting_opponent_unum"),
        })

    structural = [p for p in pipe if not set(p["v1_exclusions"] or []) & {
        "PRIORITY_SHOT", "PRIORITY_PASS", "SAFE_BACK_PASS", "NOT_KICKABLE", "PLAYMODE", "NOT_NO_SUPPORT"
    }]
    v1_elig = [p for p in pipe if p["v1_eligible"]]
    v212_elig = [p for p in pipe if p["v2_1_2_eligible"]]
    dry = 1.0 - (len(v212_elig) / len(structural)) if structural else None
    class_mix = {}
    for p in v212_elig:
        class_mix[p["v1_class"]] = class_mix.get(p["v1_class"], 0) + 1
    rej_reasons = {}
    for p in v1_elig:
        if p["reject"]:
            rej_reasons[p["certificate"]] = rej_reasons.get(p["certificate"], 0) + 1
    zero_eval_events = [p for p in v1_elig if p["evaluated_valid_opponent_count"] == 0]
    match_dist = {}
    for p in v212_elig:
        m = p.get("match") or "unknown"
        match_dist[m] = match_dist.get(m, 0) + 1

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
            row.update({
                "reject": g["reject"],
                "certificate": g.get("certificate"),
                "evaluated_valid_opponent_count": g.get("evaluated_valid_opponent_count"),
                "source": "WM",
            })
        if cycle == 1218 or "1218" in str(a.get("touch_id")):
            row["event"] = "1218"
        act_rows.append(row)
    r1218 = next((r for r in act_rows if r.get("event") == "1218"), None)

    # Compare to frozen V2.1.1 offline results
    off211 = json.loads(
        (ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_1/OFFLINE_RESULTS.json").read_text()
    )
    n211 = off211.get("funnel", {}).get("n_K0_V2_1_1_eligible")

    fails = []
    if len(nosup) < 30:
        fails.append("NO_SUPPORT")
    if len(v212_elig) < 12:
        fails.append("EXPOSURE_TOO_LOW")
    if dry is not None and dry > 0.60:
        fails.append("DRY_RATE_TOO_HIGH")
    if not (r1218 and r1218.get("reject") and r1218.get("certificate") == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE"):
        fails.append("EVENT_1218")
    if prop["false_accepts"] > 0:
        fails.append("FALSE_ACCEPT")
    if prop["empty_set_safe_accepts"] > 0:
        fails.append("EMPTY_SET_FALSE_ACCEPT")

    if "EMPTY_SET_FALSE_ACCEPT" in fails:
        verdict = "K0_V2_1_2_EMPTY_SET_FALSE_ACCEPT"
    elif "FALSE_ACCEPT" in fails:
        verdict = "K0_V2_1_2_FALSE_ACCEPT_DETECTED"
    elif "EVENT_1218" in fails:
        verdict = "K0_V2_1_2_NUMERIC_CERTIFICATION_FAILED"
    elif "EXPOSURE_TOO_LOW" in fails:
        verdict = "K0_V2_1_2_EXPOSURE_TOO_LOW"
    elif "DRY_RATE_TOO_HIGH" in fails:
        verdict = "K0_V2_1_2_DRY_RATE_TOO_HIGH"
    else:
        verdict = "K0_V2_1_2_OPPONENT_CONTRACT_RESOLVED_OFFLINE_FEASIBLE"

    offline = {
        "verdict": verdict,
        "fails": fails,
        "server_params_used": sp,
        "provenance_sha_ok": True,
        "v211_protocol_hashes_intact": True,
        "funnel": {
            "n_NO_SUPPORT": len(nosup),
            "n_structural_prefilter": len(structural),
            "n_K0_V1_eligible": len(v1_elig),
            "n_K0_V2_1_2_eligible": len(v212_elig),
            "n_rejected_among_v1": sum(1 for p in v1_elig if p["reject"]),
            "selection_rate_of_v1": (len(v212_elig) / len(v1_elig)) if v1_elig else None,
            "dry_rate_structural": dry,
            "class_mix": class_mix,
            "reject_reasons_among_v1": rej_reasons,
        },
        "evaluated_opponent_counts_among_v1": {
            "n": len(eval_counts),
            "min": min(eval_counts) if eval_counts else None,
            "median": percentile(eval_counts, 50),
            "p90": percentile(eval_counts, 90),
            "max": max(eval_counts) if eval_counts else None,
            "zero_count_events": len(zero_eval_events),
            "zero_events": zero_eval_events,
        },
        "vs_v211": {
            "v211_eligible": n211,
            "v212_eligible": len(v212_elig),
            "delta": (len(v212_elig) - n211) if n211 is not None else None,
            "note": "Geometry identical; only empty-set aggregation changed. Historical 29 had >=11 valid so funnel expected equal.",
        },
        "match_distribution_v212": match_dist,
        "event_1218_wm": r1218,
        "actuation_v1_eleven": {
            "n": len(act_rows),
            "would_reject": sum(1 for r in act_rows if r.get("reject") is True),
            "would_accept": sum(1 for r in act_rows if r.get("reject") is False),
            "rows": act_rows,
        },
        "fixtures_ok": fixtures["FIXTURES_OK"],
        "property_false_accepts": prop["false_accepts"],
        "property_empty_set_safe_accepts": prop["empty_set_safe_accepts"],
        "property_perm_mismatches": prop["permutation_decision_mismatches"],
    }
    (DOC / "OFFLINE_RESULTS.json").write_text(json.dumps(offline, indent=2) + "\n")
    (FIG / "funnel.json").write_text(json.dumps({
        "funnel": [
            ["NO_SUPPORT", len(nosup)],
            ["structural", len(structural)],
            ["V1", len(v1_elig)],
            ["V2_1_2", len(v212_elig)],
        ],
        "vs_v211": offline["vs_v211"],
    }, indent=2) + "\n")

    print("VERDICT", verdict)
    print("funnel", offline["funnel"])
    print("eval_counts", offline["evaluated_opponent_counts_among_v1"])
    print("1218", r1218)
    print("vs_v211", offline["vs_v211"])
    return 0 if verdict == "K0_V2_1_2_OPPONENT_CONTRACT_RESOLVED_OFFLINE_FEASIBLE" else 1


if __name__ == "__main__":
    sys.exit(main())
