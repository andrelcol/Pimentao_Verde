#!/usr/bin/env python3
"""C3 parity via C++ replay of dumps (same evaluateC3HybridDecision)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPLAY = ROOT / "build" / "src" / "c3_parity_replay"


def parse_c3_number(v):
    """Parse dump number: JSON number, plain string, or hex:<16> bit pattern."""
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str):
        if v.startswith("hex:") and len(v) >= 4:
            bits = int(v[4:], 16)
            import struct

            return struct.unpack("<d", struct.pack("<Q", bits))[0]
        return float(v)
    return float(v)


def cpp_replay(event: dict | str, *, trace: bool = False) -> dict:
    if not REPLAY.is_file():
        raise FileNotFoundError(f"missing {REPLAY}; build c3_parity_replay first")
    cmd = [str(REPLAY), "--stdin"]
    if trace:
        cmd.append("--trace")
    if isinstance(event, str):
        payload = event
    else:
        # Prefer lossless dump of already-parsed floats via %.17g
        def _default(o):
            raise TypeError(type(o))

        def _dumps(o):
            if isinstance(o, float):
                return format(o, ".17g")
            if isinstance(o, dict):
                return "{" + ",".join(json.dumps(k) + ":" + _dumps(v) for k, v in o.items()) + "}"
            if isinstance(o, list):
                return "[" + ",".join(_dumps(v) for v in o) + "]"
            if o is None:
                return "null"
            if isinstance(o, bool):
                return "true" if o else "false"
            if isinstance(o, int):
                return str(o)
            if isinstance(o, str):
                return json.dumps(o)
            return json.dumps(o, default=_default)

        payload = _dumps(event)
    p = subprocess.run(
        cmd,
        input=payload,
        text=True,
        capture_output=True,
        check=False,
    )
    if p.returncode != 0:
        raise RuntimeError(f"c3_parity_replay failed rc={p.returncode}: {p.stderr[:500]}")
    return json.loads(p.stdout)


def soft_key_runtime(ev: dict) -> tuple:
    sel = ev.get("selected") or {}
    ns = ev.get("no_support") or {}
    if ev.get("decision") == "NOT_ELIGIBLE":
        r = ev.get("not_eligible_reason") or ""
        if r.startswith("playmode:"):
            r = "playmode:*"
        return ("NOT_ELIGIBLE", r)
    if ev.get("decision") == "OUTLET_AVAILABLE":
        tgt = sel.get("target")
        tgt_r = None
        if tgt and tgt[0] is not None:
            tgt_r = (parse_c3_number(tgt[0]), parse_c3_number(tgt[1]))
        return (
            "OUTLET_AVAILABLE",
            int(sel.get("runner_unum")),
            tgt_r,
            sel.get("classification"),
            normalize_candidate_id(sel.get("candidate_id")),
        )
    cls = sel.get("classification")
    if not cls:
        cls = "utility_empty"
    tgt = sel.get("target")
    tgt_r = None
    if tgt and len(tgt) >= 2 and tgt[0] is not None:
        tgt_r = (parse_c3_number(tgt[0]), parse_c3_number(tgt[1]))
    return (
        "NO_SUPPORT_REGION",
        cls,
        ns.get("carrier_fallback_class"),
        normalize_candidate_id(sel.get("candidate_id")),
        tgt_r,
    )


def soft_key_replay(rep: dict) -> tuple:
    if rep.get("decision") == "NOT_ELIGIBLE":
        r = rep.get("not_eligible_reason") or ""
        if r.startswith("playmode:"):
            r = "playmode:*"
        return ("NOT_ELIGIBLE", r)
    if rep.get("decision") == "OUTLET_AVAILABLE":
        tgt = rep.get("target")
        tgt_r = (parse_c3_number(tgt[0]), parse_c3_number(tgt[1])) if tgt else None
        return (
            "OUTLET_AVAILABLE",
            int(rep.get("selected_runner")),
            tgt_r,
            rep.get("classification"),
            normalize_candidate_id(rep.get("selected_candidate_id")),
        )
    tgt = rep.get("target")
    tgt_r = (parse_c3_number(tgt[0]), parse_c3_number(tgt[1])) if tgt else None
    return (
        "NO_SUPPORT_REGION",
        rep.get("classification"),
        rep.get("carrier_fallback_class") or None,
        normalize_candidate_id(rep.get("selected_candidate_id")),
        tgt_r,
    )


def keys_match(rt: tuple, rp: tuple) -> bool:
    """Decision-level match. Target exactness reported separately for old dumps."""
    if rt[0] != rp[0]:
        return False
    if rt[0] == "NOT_ELIGIBLE":
        return rt[1] == rp[1]
    if rt[0] == "OUTLET_AVAILABLE":
        return rt[1] == rp[1] and rt[3] == rp[3]
    return rt[1] == rp[1] and (rt[2] or "") == (rp[2] or "")


def target_exact(rt: tuple, rp: tuple) -> bool:
    if rt[0] == "OUTLET_AVAILABLE":
        if rt[2] is None or rp[2] is None:
            return False
        return rt[2][0] == rp[2][0] and rt[2][1] == rp[2][1]
    if rt[0] == "NO_SUPPORT_REGION":
        rt_t = rt[4] if len(rt) > 4 else None
        rp_t = rp[4] if len(rp) > 4 else None
        if rt_t is None and rp_t is None:
            return True
        if rt_t is None or rp_t is None:
            return False
        return rt_t[0] == rp_t[0] and rt_t[1] == rp_t[1]
    return True


def normalize_candidate_id(cid) -> str | None:
    if not cid:
        return None
    # Accept legacy rU_gI_x_y and new rU_gI
    parts = str(cid).split("_")
    if len(parts) >= 2 and parts[0].startswith("r") and parts[1].startswith("g"):
        return f"{parts[0]}_{parts[1]}"
    return str(cid)


def replay_match_dir(md: Path) -> dict:
    path = md / "support_analysis.jsonl"
    events = []
    if path.is_file():
        for line in path.open(encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "c3_hybrid_shadow":
                events.append((o, line))
    n = ok = 0
    target_exact_ok = 0
    cand_id_ok = 0
    target_bit_mismatches = []
    mismatches = []
    for ev, raw in events:
        n += 1
        try:
            rep = cpp_replay(raw)
        except Exception as e:
            mismatches.append({"cycle": ev.get("cycle"), "error": str(e)})
            continue
        rt = soft_key_runtime(ev)
        rp = soft_key_replay(rep)
        if keys_match(rt, rp):
            ok += 1
            if rt[0] == "OUTLET_AVAILABLE":
                rt_cid = rt[4] if len(rt) > 4 else None
                rp_cid = rp[4] if len(rp) > 4 else None
            elif rt[0] == "NO_SUPPORT_REGION":
                rt_cid = rt[3] if len(rt) > 3 else None
                rp_cid = rp[3] if len(rp) > 3 else None
            else:
                rt_cid = rp_cid = None
            if not rt_cid or rt_cid == rp_cid:
                cand_id_ok += 1
            if target_exact(rt, rp):
                target_exact_ok += 1
            else:
                target_bit_mismatches.append(
                    {
                        "cycle": ev.get("cycle"),
                        "runtime_target": rt[2] if rt[0] == "OUTLET_AVAILABLE" else (rt[4] if len(rt) > 4 else None),
                        "replay_target": rp[2] if rp[0] == "OUTLET_AVAILABLE" else (rp[4] if len(rp) > 4 else None),
                    }
                )
        else:
            mismatches.append({"cycle": ev.get("cycle"), "runtime": rt, "replay": rp})
    return {
        "match_dir": str(md),
        "n_events": n,
        "n_matched": ok,
        "parity": ok / max(1, n),
        "decision_parity": ok / max(1, n),
        "candidate_identity_parity": cand_id_ok / max(1, n),
        "candidate_identity_matched": cand_id_ok,
        "target_exact_matched": target_exact_ok,
        "target_exact_parity": target_exact_ok / max(1, n),
        "component_parity": ok / max(1, n),
        "target_bit_mismatches_n": len(target_bit_mismatches),
        "target_bit_mismatches": target_bit_mismatches[:20],
        "mismatches": mismatches[:30],
        "engine": "c3_parity_replay_cpp",
    }


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: analyze_c3_runtime_parity.py <match_dir>...")
        return 2
    rows = [replay_match_dir(Path(a)) for a in sys.argv[1:]]
    n = sum(r["n_events"] for r in rows)
    ok = sum(r["n_matched"] for r in rows)
    tex_ok = sum(r.get("target_exact_matched", 0) for r in rows)
    bit_n = sum(r.get("target_bit_mismatches_n", 0) for r in rows)
    out = {
        "matches": rows,
        "parity": ok / max(1, n),
        "decision_parity": ok / max(1, n),
        "n_events": n,
        "n_matched": ok,
        "engine": "c3_parity_replay_cpp",
        "target_exact_matched": tex_ok,
        "target_bit_mismatches_n": bit_n,
        "target_exact_parity": tex_ok / max(1, n),
    }
    print(json.dumps(out, indent=2))
    return 0 if out["decision_parity"] >= 1.0 or n == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
