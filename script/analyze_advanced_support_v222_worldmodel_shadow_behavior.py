#!/usr/bin/env python3
"""Prospective V2.2.2 P9 behavior from WorldModel shadow dumps.

Primary analysis uses only prospective archives. Retrospective P9 study is
sensitivity-only and not mixed into primary matching.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_feasible_region as fr  # noqa: E402
import analyze_advanced_support_v222_p9_behavior as p9b  # noqa: E402
import analyze_advanced_support_v222_worldmodel_shadow_parity as parity  # noqa: E402
import preflight_referee_validity as refpre  # noqa: E402

MANIFEST = Path(
    "docs/game_analysis/advanced_support_v222_worldmodel_shadow/PRE_EXPERIMENT_MANIFEST.json"
)
OUT_DIR = Path("docs/game_analysis/advanced_support_v222_worldmodel_shadow")
REPORT = Path("docs/game_analysis/advanced_support_v222_worldmodel_shadow_behavior.md")
NO = "not_observable"
Vec = Tuple[float, float]


def match_dir_from_event(ev: Dict[str, Any]) -> Path:
    src = Path(ev.get("_source_file") or "")
    md = src.parent if src.name == "support_analysis.jsonl" else src.parent
    for _ in range(4):
        if md.name.startswith("match_"):
            break
        md = md.parent
    return md


def is_behaviorally_valid_match(match_dir: Path) -> bool:
    """Reject matches that fail referee preflight (or look like legacy force_play_on)."""
    pf = match_dir / "referee_preflight.json"
    if pf.is_file():
        try:
            row = json.loads(pf.read_text(encoding="utf-8"))
            return bool(row.get("valid_for_behavioral_analysis"))
        except Exception:
            return False
    # Fallback: evaluate on the fly (also catches historical archives).
    try:
        row = refpre.evaluate_match(match_dir)
        return bool(row.get("valid_for_behavioral_analysis"))
    except Exception:
        return False


def load_manifest() -> Dict[str, Any]:
    return json.loads(MANIFEST.read_text())


def as_vec(obj: Any) -> Optional[Vec]:
    return parity.as_vec(obj)


def collect_dump_events(archive: Path) -> List[Dict[str, Any]]:
    events = parity.load_events([archive])
    kept: List[Dict[str, Any]] = []
    rejected = 0
    seen_dirs: Dict[str, bool] = {}
    for ev in events:
        md = match_dir_from_event(ev)
        key = str(md)
        if key not in seen_dirs:
            seen_dirs[key] = is_behaviorally_valid_match(md)
            if not seen_dirs[key]:
                rejected += 1
        if seen_dirs[key]:
            kept.append(ev)
    if rejected:
        print(
            f"WARN: rejected {rejected} match dir(s) failing referee preflight under {archive}",
            file=sys.stderr,
        )
    return kept


def build_episodes(archive: Path, mode: str) -> List[Dict[str, Any]]:
    """Build treated/control episode stubs from dumps; outcomes via RCG when present."""
    eps: List[Dict[str, Any]] = []
    for ev in collect_dump_events(archive):
        if ev.get("mode") != mode:
            continue
        dec = ev.get("decision") or {}
        selected = int(dec.get("selected_index") if dec.get("selected_index") is not None else -1) >= 0
        carrier = int(ev.get("carrier_unum") or 0)
        if carrier != 9:
            continue
        if mode == "experiment_applied":
            if not (selected and dec.get("assignment_created")):
                continue
        else:
            if not (selected and ev.get("p9_shadow_selectable")):
                continue
            if dec.get("assignment_created"):
                continue

        md = match_dir_from_event(ev)
        target = as_vec(dec.get("selected_target") or dec.get("shadow_target"))
        runner = as_vec((ev.get("self") or {}).get("position"))
        carrier_pos = as_vec((ev.get("carrier") or {}).get("position"))
        ball = as_vec((ev.get("ball") or {}).get("position"))
        eps.append(
            {
                "archive": str(archive),
                "match_dir": str(md),
                "mode": mode,
                "cycle": int(ev.get("cycle") or -1),
                "runner_unum": int(ev.get("self_unum") or 0),
                "carrier_unum": carrier,
                "slot_origin": dec.get("ideal_slot"),
                "selected_index": dec.get("selected_index"),
                "selected_radial": None,
                "selected_angle": None,
                "target": target,
                "runner_pos": runner,
                "carrier_pos": carrier_pos,
                "ball_pos": ball,
                "offside_line": (ev.get("context") or {}).get("offsideLineX"),
                "dump": ev,
            }
        )
        # fill radial/angle from selected candidate
        for c in dec.get("candidates") or []:
            if int(c.get("index") if c.get("index") is not None else -1) == int(
                dec.get("selected_index") if dec.get("selected_index") is not None else -2
            ):
                eps[-1]["selected_radial"] = c.get("radial")
                eps[-1]["selected_angle"] = c.get("angle_deg")
                break
    return eps


def matching_features(e: Dict[str, Any]) -> List[float]:
    c = e.get("carrier_pos") or (0.0, 0.0)
    r = e.get("runner_pos") or (0.0, 0.0)
    b = e.get("ball_pos") or (0.0, 0.0)
    t = e.get("target") or (0.0, 0.0)
    return [
        float(c[0]),
        abs(float(c[1])),
        float(r[0]),
        abs(float(r[1])),
        float(b[0]),
        abs(float(b[1])),
        float(e.get("runner_unum") or 0),
        float(e.get("selected_radial") or 0),
        float(e.get("selected_angle") or 0),
        float(e.get("offside_line") or 0),
        math.hypot(r[0] - c[0], r[1] - c[1]),
        math.hypot(t[0] - r[0], t[1] - r[1]),
    ]


def nn_match(
    treated: List[Dict[str, Any]],
    control: List[Dict[str, Any]],
    caliper: float,
    *,
    replacement: bool,
) -> Dict[str, Any]:
    if not treated or not control:
        return {
            "n_matched": 0,
            "n_treated": len(treated),
            "n_control": len(control),
            "unmatched_treated": len(treated),
            "pairs": [],
            "balance": None,
        }
    feats_t = [matching_features(e) for e in treated]
    feats_c = [matching_features(e) for e in control]
    # robust scale
    cols = list(zip(*(feats_t + feats_c)))
    med = [statistics.median(col) for col in cols]
    mad = [
        statistics.median([abs(x - m) for x in col]) or 1.0 for col, m in zip(cols, med)
    ]

    def norm(f: List[float]) -> List[float]:
        return [(x - m) / (1.4826 * a) for x, m, a in zip(f, med, mad)]

    nt = [norm(f) for f in feats_t]
    nc = [norm(f) for f in feats_c]
    used = set()
    pairs = []
    unmatched = 0
    for i, ti in enumerate(nt):
        best_j = None
        best_d = 1e18
        for j, cj in enumerate(nc):
            if not replacement and j in used:
                continue
            # prefer same runner
            if treated[i].get("runner_unum") != control[j].get("runner_unum"):
                continue
            d = math.sqrt(sum((a - b) ** 2 for a, b in zip(ti, cj)))
            if d < best_d:
                best_d = d
                best_j = j
        if best_j is None or best_d > caliper:
            # relax runner constraint
            for j, cj in enumerate(nc):
                if not replacement and j in used:
                    continue
                d = math.sqrt(sum((a - b) ** 2 for a, b in zip(ti, cj)))
                if d < best_d:
                    best_d = d
                    best_j = j
        if best_j is None or best_d > caliper:
            unmatched += 1
            continue
        used.add(best_j)
        pairs.append({"treated_idx": i, "control_idx": best_j, "distance": best_d})
    return {
        "n_matched": len(pairs),
        "n_treated": len(treated),
        "n_control": len(control),
        "unmatched_treated": unmatched,
        "pairs": pairs,
        "replacement": replacement,
        "balance": {
            "note": "SMD on normalized matching features; descriptive",
            "mean_pair_distance": statistics.mean([p["distance"] for p in pairs]) if pairs else NO,
        },
    }


def classify_bottleneck(class_counts: Counter, n: int) -> str:
    if n < 15:
        return "DATA_INSUFFICIENT"
    if not class_counts:
        return "DATA_INSUFFICIENT"
    top, cnt = class_counts.most_common(1)[0]
    if cnt / n < 0.4:
        return "MIXED"
    mapping = {
        "A_TARGET_NOT_USEFUL": "TARGET_GEOMETRY",
        "B_RUNNER_DID_NOT_ARRIVE": "ARRIVAL",
        "C_OPTION_TOO_SHORT": "OPTION_PERSISTENCE",
        "D_OPTION_AVAILABLE_NOT_USED": "CARRIER_DECISION",
        "E_OPTION_USED_NO_PROGRESSION": "CONTINUATION",
        "F_OPTION_USED_AND_PROGRESSED": "CONTINUATION",
        "G_POSSESSION_ENDED_BEFORE_EFFECT": "POSSESSION_HORIZON",
        "H_NOT_OBSERVABLE": "DATA_INSUFFICIENT",
    }
    return mapping.get(top, "MIXED")


def evidence_label(m: Dict[str, Any], n_t: int, n_c: int, n_pairs: int, parity_pass: bool, classes: Counter) -> str:
    if not parity_pass or n_t < 15 or n_c < 15 or n_pairs < 10:
        return "BEHAVIORAL_DATA_INSUFFICIENT"
    if classes.get("F_OPTION_USED_AND_PROGRESSED", 0) >= 1 and classes.get("A_TARGET_NOT_USEFUL", 0) / max(n_t, 1) < 0.5:
        return "BEHAVIORAL_SIGNAL_POSITIVE"
    if classes.get("A_TARGET_NOT_USEFUL", 0) / max(n_t, 1) >= 0.5:
        return "BEHAVIORAL_SIGNAL_NEGATIVE"
    return "BEHAVIORAL_SIGNAL_MIXED"


def episode_key(archive: Path, e: Dict[str, Any]) -> str:
    """Stable join id matching p9 extractors: archive|match|runner|cycle."""
    md = Path(e["match_dir"])
    return f"{archive.name}|{md.name}|{e.get('runner_unum')}|{e.get('cycle')}"


def load_thresholds() -> Dict[str, Any]:
    thr_path = Path("docs/game_analysis/advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json")
    if thr_path.is_file():
        return json.loads(thr_path.read_text(encoding="utf-8"))
    return {
        "numeric_thresholds_preregistered": {
            "forward_x_margin_m": 1.0,
            "relevant_x_gain_m": 1.0,
            "corridor_block_clearance_m": 1.2,
            "arrival_margin_s": 0.0,
            "option_persist_min_cycles": 2,
            "reach_useful_m": 3.0,
            "approach_radius_m": 5.0,
            "progression_min_dx_m": 2.0,
            "forward_pass_min_dx_m": 1.0,
            "backward_max_dx_m": -1.0,
        }
    }


def structured_h(
    *,
    error_type: str,
    missing_field: Optional[str],
    event_type: str,
    source_file: Optional[str],
    match_id: str,
    block_id: Optional[str],
    unum: Any,
    created_cycle: Any,
    stage: str,
    detail: Optional[str] = None,
) -> Dict[str, Any]:
    """H_NOT_OBSERVABLE with explicit structured reason (never a bare Exception str)."""
    return {
        "class": "H_NOT_OBSERVABLE",
        "ANY_REAL_PASS_OPTION_CREATED": False,
        "REAL_FORWARD_OPTION_CREATED": False,
        "OPTION_LIFETIME": 0,
        "passed_to_runner": False,
        "target_useful": False,
        "POSSESSION_PROGRESSED": False,
        "error_type": error_type,
        "missing_field": missing_field,
        "event_type": event_type,
        "source_file": source_file,
        "match_id": match_id,
        "block_id": block_id,
        "unum": unum,
        "created_cycle": created_cycle,
        "stage": stage,
        "detail": detail,
    }


def block_id_from_match(match_dir: Path) -> Optional[str]:
    for part in match_dir.parts:
        if part.startswith("block_"):
            return part
    return None


def build_syn_episode(
    archive: Path,
    e: Dict[str, Any],
    *,
    require_key: bool = True,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Build p9b.simulate_episode input. Returns (syn, error_h_or_None)."""
    md = Path(e["match_dir"])
    src = (e.get("dump") or {}).get("_source_file")
    bid = block_id_from_match(md)
    if not e.get("target"):
        return None, structured_h(
            error_type="MISSING_REQUIRED_FIELD",
            missing_field="target",
            event_type="v222_worldmodel_shadow",
            source_file=src,
            match_id=md.name,
            block_id=bid,
            unum=e.get("runner_unum"),
            created_cycle=e.get("cycle"),
            stage="syn_build",
        )
    if not e.get("runner_pos"):
        return None, structured_h(
            error_type="MISSING_REQUIRED_FIELD",
            missing_field="runner_pos",
            event_type="v222_worldmodel_shadow",
            source_file=src,
            match_id=md.name,
            block_id=bid,
            unum=e.get("runner_unum"),
            created_cycle=e.get("cycle"),
            stage="syn_build",
        )
    rcg = p9b.find_rcg(md) if md.is_dir() else None
    if not rcg:
        return None, structured_h(
            error_type="MISSING_REQUIRED_FIELD",
            missing_field="rcg",
            event_type="v222_worldmodel_shadow",
            source_file=src,
            match_id=md.name,
            block_id=bid,
            unum=e.get("runner_unum"),
            created_cycle=e.get("cycle"),
            stage="syn_build",
        )
    try:
        _ = fr.RcgIndex(rcg)
    except (OSError, ValueError, KeyError) as ex:
        return None, structured_h(
            error_type="RCG_INDEX_FAILED",
            missing_field="rcg_index",
            event_type="rcg",
            source_file=str(rcg),
            match_id=md.name,
            block_id=bid,
            unum=e.get("runner_unum"),
            created_cycle=e.get("cycle"),
            stage="rcg_index",
            detail=f"{type(ex).__name__}: {ex}",
        )
    side = p9b.load_side(md)
    key = episode_key(archive, e)
    if require_key and not key:
        return None, structured_h(
            error_type="MISSING_REQUIRED_FIELD",
            missing_field="key",
            event_type="synthetic_episode",
            source_file=src,
            match_id=md.name,
            block_id=bid,
            unum=e.get("runner_unum"),
            created_cycle=e.get("cycle"),
            stage="syn_build",
        )
    syn: Dict[str, Any] = {
        "key": key,
        "archive_id": archive.name,
        "match_id": md.name,
        "match_dir": str(md),
        "runner_unum": e["runner_unum"],
        "index_cycle": e["cycle"],
        "assignment_created_cycle": e["cycle"],
        "carrier_unum": 9,
        "target": list(e["target"]),
        "runner_pos": list(e["runner_pos"]),
        "carrier_pos": list(e["carrier_pos"]) if e.get("carrier_pos") else list(e["runner_pos"]),
        "ball_pos": list(e["ball_pos"]) if e.get("ball_pos") else list(e["carrier_pos"] or e["runner_pos"]),
        "slot_origin": e.get("slot_origin"),
        "ideal_slot": e.get("slot_origin"),
        "radial_fraction": e.get("selected_radial"),
        "angular_offset": e.get("selected_angle"),
        "rcg": str(rcg),
        "side": side,
        "opponents": {
            int(r["unum"]): list(as_vec(r["position"]))
            for r in (e["dump"].get("opponents") or [])
            if r.get("unum") and as_vec(r.get("position"))
        },
        "teammates": {
            int(r["unum"]): list(as_vec(r["position"]))
            for r in (e["dump"].get("teammates") or [])
            if r.get("unum") and as_vec(r.get("position"))
        },
        "offside_line_x": float(e.get("offside_line") or 0.0),
        "post15_ok": True,
    }
    if e.get("carrier_pos"):
        syn["teammates"][9] = list(e["carrier_pos"])
    if e.get("runner_pos"):
        syn["teammates"][int(e["runner_unum"])] = list(e["runner_pos"])
    return syn, None


def simulate_one(
    archive: Path,
    e: Dict[str, Any],
    thr_m: Dict[str, Any],
    *,
    is_shadow: bool,
    strict: bool,
) -> Dict[str, Any]:
    syn, err = build_syn_episode(archive, e)
    if err is not None:
        if strict:
            raise RuntimeError(json.dumps(err))
        return err
    md = Path(e["match_dir"])
    try:
        return p9b.simulate_episode(syn, thr_m, is_shadow=is_shadow)
    except KeyError as ex:
        # Structured — do not stringify bare KeyError("'key'") as the only signal.
        info = structured_h(
            error_type="KeyError",
            missing_field=str(ex.args[0]) if ex.args else None,
            event_type="simulate_episode",
            source_file=(e.get("dump") or {}).get("_source_file"),
            match_id=md.name,
            block_id=block_id_from_match(md),
            unum=e.get("runner_unum"),
            created_cycle=e.get("cycle"),
            stage="simulate_episode",
            detail=repr(ex),
        )
        if strict:
            raise
        return info
    except (OSError, ValueError, TypeError, AttributeError) as ex:
        info = structured_h(
            error_type=type(ex).__name__,
            missing_field=None,
            event_type="simulate_episode",
            source_file=(e.get("dump") or {}).get("_source_file"),
            match_id=md.name,
            block_id=block_id_from_match(md),
            unum=e.get("runner_unum"),
            created_cycle=e.get("cycle"),
            stage="simulate_episode",
            detail=str(ex),
        )
        if strict:
            raise
        return info


def nearest_control_diagnostics(
    treated: List[Dict[str, Any]],
    control: List[Dict[str, Any]],
    caliper: float,
) -> Dict[str, Any]:
    """Explain unmatched treated under frozen matcher (same features/caliper)."""
    if not treated or not control:
        return {"unmatched": [], "feature_names": []}
    feats_t = [matching_features(e) for e in treated]
    feats_c = [matching_features(e) for e in control]
    cols = list(zip(*(feats_t + feats_c)))
    med = [statistics.median(col) for col in cols]
    mad = [statistics.median([abs(x - m) for x in col]) or 1.0 for col, m in zip(cols, med)]

    def norm(f: List[float]) -> List[float]:
        return [(x - m) / (1.4826 * a) for x, m, a in zip(f, med, mad)]

    nt = [norm(f) for f in feats_t]
    nc = [norm(f) for f in feats_c]
    names = [
        "carrier_x",
        "carrier_abs_y",
        "runner_x",
        "runner_abs_y",
        "ball_x",
        "ball_abs_y",
        "runner_unum",
        "selected_radial",
        "selected_angle",
        "offside_line",
        "runner_carrier_dist",
        "target_runner_dist",
    ]
    unmatched = []
    for i, ti in enumerate(nt):
        best_same = None
        best_any = None
        for j, cj in enumerate(nc):
            d = math.sqrt(sum((a - b) ** 2 for a, b in zip(ti, cj)))
            same = treated[i].get("runner_unum") == control[j].get("runner_unum")
            if same and (best_same is None or d < best_same[0]):
                best_same = (d, j)
            if best_any is None or d < best_any[0]:
                best_any = (d, j)
        # component contribution vs nearest any-runner control
        j_star = best_any[1] if best_any else None
        contrib = []
        if j_star is not None:
            for name, a, b in zip(names, ti, nc[j_star]):
                contrib.append({"feature": name, "abs_diff": abs(a - b), "treated": a, "control": b})
            contrib.sort(key=lambda r: -r["abs_diff"])
        unmatched.append(
            {
                "treated_idx": i,
                "block_id": block_id_from_match(Path(treated[i]["match_dir"])),
                "cycle": treated[i].get("cycle"),
                "runner_unum": treated[i].get("runner_unum"),
                "nearest_same_runner_distance": best_same[0] if best_same else None,
                "nearest_any_runner_distance": best_any[0] if best_any else None,
                "within_caliper_same_runner": bool(best_same and best_same[0] <= caliper),
                "within_caliper_any_runner": bool(best_any and best_any[0] <= caliper),
                "dominant_feature_diffs": contrib[:5],
            }
        )
    return {
        "caliper": caliper,
        "feature_names": names,
        "per_treated_nearest": unmatched,
        "n_beyond_caliper_even_relaxed": sum(
            1 for u in unmatched if not u["within_caliper_any_runner"]
        ),
        "n_beyond_caliper_same_runner_only": sum(
            1
            for u in unmatched
            if (not u["within_caliper_same_runner"]) and u["within_caliper_any_runner"]
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--archive", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    ap.add_argument(
        "--strict",
        action="store_true",
        help="Do not swallow simulate_episode exceptions; print traceback and abort on first error.",
    )
    args = ap.parse_args()
    m = load_manifest()
    archive = args.archive
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    thr_m = load_thresholds()
    analysis_errors: List[Dict[str, Any]] = []

    events = collect_dump_events(archive)
    par = parity.summarize(events)
    (out / "parity_summary.json").write_text(json.dumps({k: v for k, v in par.items() if k != "rows"}, indent=2) + "\n")
    (out / "parity_details.json").write_text(json.dumps(par, indent=2) + "\n")

    treated = build_episodes(archive, "experiment_applied")
    control = build_episodes(archive, "control_shadow")

    treated_out: List[Dict[str, Any]] = []
    for e in treated:
        if args.strict:
            try:
                treated_out.append(
                    simulate_one(archive, e, thr_m, is_shadow=False, strict=True)
                )
            except Exception:
                import traceback

                md = Path(e["match_dir"])
                print(
                    "STRICT_FAIL",
                    json.dumps(
                        {
                            "block_id": block_id_from_match(md),
                            "match_id": md.name,
                            "arm": "experiment_applied",
                            "unum": e.get("runner_unum"),
                            "cycle": e.get("cycle"),
                            "match_dir": str(md),
                        }
                    ),
                    file=sys.stderr,
                )
                traceback.print_exc()
                return 2
        else:
            row = simulate_one(archive, e, thr_m, is_shadow=False, strict=False)
            treated_out.append(row)
            if row.get("error_type"):
                analysis_errors.append({**row, "arm": "experiment_applied"})

    shadow_out: List[Dict[str, Any]] = []
    for e in control:
        row = simulate_one(archive, e, thr_m, is_shadow=True, strict=False)
        shadow_out.append(row)
        if row.get("error_type"):
            analysis_errors.append({**row, "arm": "control_shadow"})

    caliper = float(m["matching"]["caliper"])
    match_nr = nn_match(treated, control, caliper, replacement=False)
    match_r = nn_match(treated, control, caliper, replacement=True)
    match_diag = nearest_control_diagnostics(treated, control, caliper)
    # Mark which treated were matched
    matched_t = {p["treated_idx"] for p in match_nr.get("pairs") or []}
    for u in match_diag["per_treated_nearest"]:
        u["matched_in_primary"] = u["treated_idx"] in matched_t

    class_counts = Counter(o.get("class") for o in treated_out)
    funnel = {
        "SELECTED": len(treated),
        "TARGET_USEFUL": sum(1 for o in treated_out if o.get("target_useful")),
        "REAL_OPTION_CREATED": sum(1 for o in treated_out if o.get("ANY_REAL_PASS_OPTION_CREATED")),
        "OPTION_PERSISTED": sum(1 for o in treated_out if (o.get("OPTION_LIFETIME") or 0) >= 2),
        "PASS_TO_RUNNER": sum(1 for o in treated_out if o.get("passed_to_runner")),
        # Continuous primary outcome (ball dx over window); not the F-class conjunction.
        "POSSESSION_PROGRESSION_GE_1_5": sum(
            1
            for o in treated_out
            if isinstance(o.get("POSSESSION_PROGRESSION"), (int, float))
            and o["POSSESSION_PROGRESSION"] >= 1.5
        ),
        "OPTION_USED_AND_PROGRESSED": sum(1 for o in treated_out if o.get("class") == "F_OPTION_USED_AND_PROGRESSED"),
        "APPROACHED": sum(
            1
            for o in treated_out
            if isinstance(o.get("min_runner_target_dist"), (int, float))
            and o["min_runner_target_dist"] <= float(
                (thr_m.get("numeric_thresholds_preregistered") or {}).get("approach_radius_m", 5.0)
            )
        ),
        "REACHED": sum(1 for o in treated_out if o.get("RUNNER_REACHED_USEFUL_REGION")),
    }
    bottleneck = classify_bottleneck(class_counts, len(treated))
    evidence = evidence_label(
        m, len(treated), len(control), match_nr["n_matched"], bool(par.get("pass")), class_counts
    )

    summary = {
        "archive": str(archive),
        "parity": {k: par[k] for k in par if k != "rows"},
        "n_treated_p9": len(treated),
        "n_control_p9": len(control),
        "matching_no_replacement": match_nr,
        "matching_with_replacement": {k: match_r[k] for k in match_r if k != "pairs"},
        "funnel": funnel,
        "class_counts": dict(class_counts),
        "bottleneck": bottleneck,
        "evidence_label": evidence,
        "v222_default_false": True,
        "blocks_not_causally_paired": True,
        "n_analysis_errors": len(analysis_errors),
        "n_observable_treated": sum(
            1 for o in treated_out if o.get("class") != "H_NOT_OBSERVABLE"
        ),
    }
    (out / "behavior_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "behavioral_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "episode_dataset.json").write_text(
        json.dumps({"treated": treated, "control": control, "treated_outcomes": treated_out}, indent=2) + "\n"
    )
    (out / "treated_outcomes.json").write_text(json.dumps(treated_out, indent=2) + "\n")
    (out / "shadow_outcomes.json").write_text(json.dumps(shadow_out, indent=2) + "\n")
    (out / "matched_pairs.json").write_text(json.dumps(match_nr, indent=2) + "\n")
    (out / "matching_diagnostics.json").write_text(
        json.dumps(
            {
                "caliper": caliper,
                "min_adequate_pairs": m["matching"].get("min_adequate_pairs", 10),
                "primary_no_replacement": match_nr,
                "with_replacement_summary": {k: match_r[k] for k in match_r if k != "pairs"},
                "nearest_control": match_diag,
            },
            indent=2,
        )
        + "\n"
    )
    (out / "analysis_errors.json").write_text(json.dumps(analysis_errors, indent=2) + "\n")

    REPORT.write_text(
        "\n".join(
            [
                "# Advanced Support V2.2.2 WorldModel Shadow — Behavioral",
                "",
                f"**Evidence:** `{evidence}`",
                f"**Bottleneck:** `{bottleneck}`",
                "",
                "Prospective dump-based study. F15 frozen. V222 remains default false.",
                "Blocks are not causally paired (no shared seed).",
                "",
                "## Parity (perceived WM only)",
                f"- generation: {par.get('generation_parity')}",
                f"- validation: {par.get('validation_parity')}",
                f"- selection: {par.get('selection_parity')}",
                f"- pass: {par.get('pass')}",
                "",
                "## Sample",
                f"- treated P9: {len(treated)}",
                f"- shadow-selectable P9 controls: {len(control)}",
                f"- matched pairs (no replacement): {match_nr.get('n_matched')}",
                f"- unmatched treated: {match_nr.get('unmatched_treated')}",
                "",
                "## Funnel (treated)",
                "```",
                json.dumps(funnel, indent=2),
                "```",
                "",
                "## Classes",
                "```",
                json.dumps(dict(class_counts), indent=2),
                "```",
                "",
                "## Matching balance",
                "```",
                json.dumps(match_nr.get("balance"), indent=2),
                "```",
                "",
            ]
        )
        + "\n"
    )
    print(json.dumps({k: summary[k] for k in summary if k != "matching_no_replacement"}, indent=2))
    print("MATCHED", match_nr.get("n_matched"), "EVIDENCE", evidence, "BOTTLENECK", bottleneck)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
