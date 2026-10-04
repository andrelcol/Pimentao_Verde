#!/usr/bin/env python3
"""PenaltyQuickWinAudit — static code inspection for penalty shootout behavior.

Scans penalty-related source without running matches. Writes a structured report
to /tmp/pv_debug/penalty_quick_win_audit.txt by default.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_OUT = "/tmp/pv_debug/penalty_quick_win_audit.txt"

SEARCH_TERMS = [
    "Penalty",
    "penalty",
    "penalty_kick",
    "penalty_taken",
    "penalty_ready",
    "penalty_setup",
    "goalie",
    "setplay",
    "Bhv_SetPlay",
    "Bhv_Penalty",
    "penAllowMultKicks",
    "doOneKickShoot",
    "doGoalie",
    "isPenaltyKickMode",
]

KEY_FILES = [
    "src/setplay/bhv_penalty_kick.cpp",
    "src/setplay/bhv_penalty_kick.h",
    "src/sample_player.cpp",
    "src/strategy.cpp",
    "src/setplay/bhv_set_play.cpp",
    "lib/rcsc/player/penalty_kick_state.cpp",
    "lib/rcsc/player/penalty_kick_state.h",
    "src/chain_action/shoot_generator.cpp",
    "src/chain_action/bhv_strict_check_shoot.cpp",
    "src/chain_action/body_force_shoot.cpp",
]


@dataclass
class PolicyEval:
    name: str
    summary: str
    open_play_risk: str
    rule_risk: str
    miss_risk: str
    goalie_early_risk: str
    effort: str
    test_needed: str
    verdict: str


@dataclass
class AuditReport:
    lines: List[str] = field(default_factory=list)

    def add(self, text: str = "") -> None:
        self.lines.append(text)

    def section(self, title: str) -> None:
        self.add("")
        self.add("=" * 72)
        self.add(title)
        self.add("=" * 72)

    def dump(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.lines) + "\n")


def read_file(rel_path: str) -> str:
    path = os.path.join(REPO_ROOT, rel_path)
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def grep_repo(pattern: str, glob: str = "*.cpp") -> List[Tuple[str, int, str]]:
    hits: List[Tuple[str, int, str]] = []
    src = os.path.join(REPO_ROOT, "src")
    lib = os.path.join(REPO_ROOT, "lib")
    for root in (src, lib):
        if not os.path.isdir(root):
            continue
        for dirpath, _, filenames in os.walk(root):
            for name in filenames:
                if not name.endswith((".cpp", ".h")):
                    continue
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, REPO_ROOT)
                try:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        for i, line in enumerate(f, 1):
                            if re.search(pattern, line, re.IGNORECASE):
                                hits.append((rel, i, line.rstrip()))
                except OSError:
                    continue
    return hits


def extract_function_block(text: str, func_name: str, max_lines: int = 40) -> List[str]:
    pattern = rf"^(bool|void|rcsc::Vector2D)\s+\w+::{func_name}\s*\("
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if re.search(pattern, line):
            start = i
            break
    if start is None:
        return [f"(function {func_name} not found)"]
    block = lines[start : start + max_lines]
    return block


def json_flag_status() -> Dict[str, Optional[bool]]:
    flags = {
        "UsePenaltyKickQuickWin": None,
        "UsePenaltyGoalieQuickWin": None,
        "UseCenterInsideSelectionPreference": None,
        "EnableU10SecondLineRunnerProbe": None,
    }
    for rel in (
        "src/data/settings/pimentao_verde.json",
        "src/data/settings/helios2025.json",
    ):
        text = read_file(rel)
        for key in list(flags):
            m = re.search(rf'"{key}"\s*:\s*(true|false)', text)
            if m:
                flags[key] = m.group(1) == "true"
    return flags


def check_infra() -> Dict[str, str]:
    out: Dict[str, str] = {}
    try:
        pg = subprocess.run(
            ["pgrep", "-af", "rcssserver|penalty_quick_win"],
            capture_output=True,
            text=True,
            check=False,
        )
        out["orphan_processes"] = pg.stdout.strip() or "none"
    except OSError:
        out["orphan_processes"] = "unknown"
    parallel = []
    tmp = "/tmp"
    if os.path.isdir(tmp):
        for name in os.listdir(tmp):
            if name.startswith("pv_parallel_"):
                parallel.append(name)
    out["pv_parallel_dirs"] = ", ".join(parallel) if parallel else "none"
    return out


def build_policies() -> List[PolicyEval]:
    return [
        PolicyEval(
            name="P1 — cobrador mira canto alternado",
            summary=(
                "doOneKickShoot já escolhe canto (goalHalfWidth-1.8) oposto ao GR; "
                "sem alternância determinística por cycle/match."
            ),
            open_play_risk="nenhum se gated em isPenaltyKickMode()",
            rule_risk="baixo — chute único dentro das regras",
            miss_risk="médio — canto agressivo pode errar largo",
            goalie_early_risk="n/a",
            effort="<1h — estender doOneKickShoot com seed por match",
            test_needed="shootout curto ou log-only",
            verdict="quick win candidato (flag UsePenaltyKickQuickWin)",
        ),
        PolicyEval(
            name="P2 — evitar chute central",
            summary=(
                "getShootTarget sem GR retorna centro (theirTeamGoalPos); "
                "doOneKickShoot já evita centro quando GR visível."
            ),
            open_play_risk="nenhum se scoped",
            rule_risk="baixo",
            miss_risk="baixo — deslocar centro para canto seguro",
            goalie_early_risk="n/a",
            effort="<30min — guard clause em getShootTarget fallback",
            test_needed="log-only primeiro",
            verdict="quick win complementar a P1",
        ),
        PolicyEval(
            name="P3 — goleiro escolhe lado no chute",
            summary=(
                "doGoalie/getPoint posiciona na bissetriz bola–gol; "
                "intercept reativo; sem commit lateral explícito pré-chute."
            ),
            open_play_risk="nenhum se scoped",
            rule_risk="médio — penMaxGoalieDistX limita avanço",
            miss_risk="n/a",
            goalie_early_risk="médio — antecipação pode violar distância máx",
            effort="2–4h — refatorar doGoalie",
            test_needed="shootout dedicado + replay goalie dist",
            verdict="precisa teste; não quick win hoje",
        ),
        PolicyEval(
            name="P4 — goleiro cobre centro se adversário não chuta canto",
            summary="getPoint tende ao centro geométrico; fallback conservador parcial.",
            open_play_risk="nenhum se scoped",
            rule_risk="baixo",
            miss_risk="n/a",
            goalie_early_risk="baixo",
            effort="1–2h",
            test_needed="shootout",
            verdict="secundário; acoplado a P3",
        ),
        PolicyEval(
            name="P5 — log-only penalty decisions",
            summary=(
                "Sem game_analysis penalty logs hoje; Penalti.txt local desabilitado (#if log)."
            ),
            open_play_risk="nenhum",
            rule_risk="nenhum",
            miss_risk="nenhum",
            goalie_early_risk="nenhum",
            effort="1–2h — probe JSONL em doOneKickShoot/doGoalie",
            test_needed="1 shootout smoke",
            verdict="implementar antes de P1/P3 se quiser evidência",
        ),
    ]


def run_audit(output_path: str) -> AuditReport:
    r = AuditReport()
    r.section("PenaltyQuickWinAudit — static code inspection")
    r.add(f"repo: {REPO_ROOT}")
    r.add(f"output: {output_path}")

    # --- Etapa A: code map ---
    r.section("A. Código encontrado")

    r.add("")
    r.add("Entry point (sample_player.cpp):")
    sp = read_file("src/sample_player.cpp")
    for line in sp.splitlines()[530:542]:
        r.add(f"  {line}")

    r.add("")
    r.add("Bhv_PenaltyKick::execute play-mode dispatch:")
    pk = read_file("src/setplay/bhv_penalty_kick.cpp")
    for line in pk.splitlines()[108:178]:
        if "case GameMode::" in line or "return do" in line or "break;" in line:
            r.add(f"  {line.strip()}")

    r.add("")
    r.add("Kicker pipeline (doKicker):")
    for line in extract_function_block(pk, "doKicker", 35):
        r.add(f"  {line}")

    r.add("")
    r.add("One-kick shoot (doOneKickShoot corner logic):")
    for line in extract_function_block(pk, "doOneKickShoot", 30):
        r.add(f"  {line}")

    r.add("")
    r.add("Goalie setup / primary path:")
    r.add("  doGoalieSetup → linha de gol, penMaxGoalieDistX")
    r.add("  doGoalie → catch/intercept/getPoint/Body_GoToPoint (~400 lines)")

    r.add("")
    r.add("Chain integration in penalty (doDribbleWhitball):")
    r.add("  Bhv_ChainAction().execute() when penAllowMultKicks=true")

    r.add("")
    r.add("Arquivos-chave:")
    for rel in KEY_FILES:
        exists = os.path.isfile(os.path.join(REPO_ROOT, rel))
        r.add(f"  {'OK' if exists else 'MISSING':7s}  {rel}")

    r.add("")
    r.add("Term hits (top files by count):")
    term_counts: Dict[str, int] = {}
    for term in ("isPenaltyKickMode", "Bhv_PenaltyKick", "doOneKickShoot", "penAllowMultKicks"):
        hits = grep_repo(re.escape(term))
        term_counts[term] = len(hits)
        r.add(f"  {term}: {len(hits)} hits")
    file_counts: Dict[str, int] = {}
    for term in SEARCH_TERMS[:8]:
        for rel, _, _ in grep_repo(re.escape(term)):
            file_counts[rel] = file_counts.get(rel, 0) + 1
    top_files = sorted(file_counts.items(), key=lambda x: -x[1])[:12]
    for rel, cnt in top_files:
        r.add(f"    {cnt:4d}  {rel}")

    # --- Etapa B: practical diagnosis ---
    r.section("B. Diagnóstico prático")

    q_and_a = [
        (
            "1. Existe comportamento dedicado para penaltes?",
            "SIM — Bhv_PenaltyKick cobre shootout (PenaltySetup/Ready/Taken/Score/Miss). "
            "Penalti de jogo (PenaltyOnfield/Foul) cai em Bhv_SetPlay, não neste behavior.",
        ),
        (
            "2. O cobrador escolhe canto ou chuta genérico?",
            "DEPENDE de penAllowMultKicks. "
            "false → doOneKickShoot (canto oposto ao GR, SmartKick 96% max). "
            "true → StrictCheckShoot tentado primeiro; senão dribble/chain/hold legacy.",
        ),
        (
            "3. O goleiro tem heurística ou fica passivo?",
            "Heurística ativa: setup na linha, catch, intercept, getPoint (bissetriz), "
            "Body_GoToPoint. Não passivo, mas complexo e difícil de calibrar.",
        ),
        (
            "4. Comportamento ativo para nosso time?",
            "SIM — sample_player roteia isPenaltyKickMode() → Bhv_PenaltyKick().execute().",
        ),
        (
            "5. Bug óbvio de play mode?",
            "strategy.cpp: segundo branch isPenaltyKickMode() duplicado (dead code OurSetPlay). "
            "PenaltyOnfield_/PenaltyFoul_ no switch não fazem nada (break vazio).",
        ),
        (
            "6. Quick win seguro?",
            "SIM condicional — P5 log-only + P1/P2 gated em doOneKickShoot; "
            "evitar mexer em doGoalie hoje.",
        ),
    ]
    for q, a in q_and_a:
        r.add("")
        r.add(q)
        r.add(f"  → {a}")

    # --- Behavior summaries ---
    r.section("C. Comportamento atual do cobrador")
    r.add(
        "Fluxo PenaltyTaken_: StrictCheckShoot(0.5/0.3) → "
        "se !penAllowMultKicks: doOneKickShoot; "
        "senão: intercept + doDribbleWhitball (ChainAction, hold, doforceshoot, doShoot)."
    )
    r.add("Target selection: doOneKickShoot usa corner_y = goalHalfWidth - 1.8; "
          "inverte Y se GR à direita/esquerda ou body hint.")
    r.add("Randomização: ciclo % 5 em hold path; sem seed por match no one-kick path.")
    r.add("Potência: ballSpeedMax * 0.96 (one-kick), 0.95 (doShoot close).")

    r.section("D. Comportamento atual do goleiro")
    r.add("Setup: centro da linha, x = goalLine - penMaxGoalieDistX + 0.1.")
    r.add("Taken: catch se catchable; tackle; intercept se vel>1.8; getPoint + GoToPoint.")
    r.add("getPoint: posição na bissetriz bola→gol, clamp x≥30, correção lateral.")
    r.add("doGoalieBasicMove existe mas não é o path principal em PenaltyTaken_.")
    r.add("Log: ..//..//log//Penalti.txt sob #if log (desligado).")

    r.section("E. Gaps / bugs")
    r.add("- Sem flags JSON UsePenaltyKickQuickWin / UsePenaltyGoalieQuickWin.")
    r.add("- Sem game_analysis penalty JSONL (zero telemetria para A/B).")
    r.add("- penAllowMultKicks=true expõe path legacy (chain/dribble) imprevisível.")
    r.add("- getShootTarget sem GR → alvo central (risco em multi-kick).")
    r.add("- strategy.cpp duplicate isPenaltyKickMode branch (cosmético).")
    r.add("- PenaltyOnfield_/PenaltyFoul_ não tratados em Bhv_PenaltyKick (set play separado).")
    r.add("- Nenhum runner de shootout dedicado no repo.")

    # --- Policies ---
    r.section("F. Policies P1–P5")
    for p in build_policies():
        r.add("")
        r.add(p.name)
        r.add(f"  Resumo: {p.summary}")
        r.add(f"  Open play: {p.open_play_risk}")
        r.add(f"  Regra: {p.rule_risk}")
        r.add(f"  Erro p/ fora: {p.miss_risk}")
        r.add(f"  GR cedo: {p.goalie_early_risk}")
        r.add(f"  Esforço: {p.effort}")
        r.add(f"  Teste: {p.test_needed}")
        r.add(f"  Veredito: {p.verdict}")

    r.section("G. Melhor quick win")
    r.add(
        "P5 (log-only probe) + P1 (canto alternado determinístico em doOneKickShoot) "
        "com flag UsePenaltyKickQuickWin=false default."
    )
    r.add(
        "Escopo: apenas isPenaltyKickMode() && PenaltyTaken_ && isKickTaker; "
        "não tocar Chain/pass/shoot_generator open play."
    )
    r.add("P2 como guard clause no fallback sem GR. P3/P4 adiar.")

    r.section("H. Implementar hoje?")
    r.add("NÃO implementar behavior hoje — apenas auditoria.")
    r.add("Próximo passo sugerido:")
    r.add("  1) P5 log-only probe (EnablePenaltyDecisionProbe ou similar, default false)")
    r.add("  2) P1 gated atrás de UsePenaltyKickQuickWin=false")
    r.add("  3) build + inspeção manual; shootout smoke se houver tempo")

    r.section("I. Como testar")
    r.add("- Build: ./script/build_all.sh (ou run_local)")
    r.add("- Não existe script run_penalty_shootout.sh — criar runner mínimo futuro")
    r.add("- Alternativa: partida com penalty shootout no fim (time-consuming)")
    r.add("- Validar logs JSONL: target_x/y, corner_side, penAllowMultKicks, game_mode")
    r.add("- Confirmar zero hits em open play (grep game_analysis com play_on only)")

    r.section("J. Confirmações")
    flags = json_flag_status()
    infra = check_infra()
    r.add(f"UseCenterInsideSelectionPreference: {flags.get('UseCenterInsideSelectionPreference')}")
    r.add(f"EnableU10SecondLineRunnerProbe: {flags.get('EnableU10SecondLineRunnerProbe')}")
    r.add(f"UsePenaltyKickQuickWin: {flags.get('UsePenaltyKickQuickWin')} (não existe ainda)")
    r.add(f"UsePenaltyGoalieQuickWin: {flags.get('UsePenaltyGoalieQuickWin')} (não existe ainda)")
    r.add(f"Open play: intocado nesta auditoria (somente leitura).")
    r.add(f"Processos órfãos: {infra['orphan_processes']}")
    r.add(f"/tmp/pv_parallel_*: {infra['pv_parallel_dirs']}")
    r.add("Commit: NÃO — aguardar revisão manual.")

    return r


def main() -> None:
    parser = argparse.ArgumentParser(description="PenaltyQuickWinAudit static inspection")
    parser.add_argument(
        "-o",
        "--output",
        default=DEFAULT_OUT,
        help=f"Report path (default: {DEFAULT_OUT})",
    )
    args = parser.parse_args()
    report = run_audit(args.output)
    report.dump(args.output)
    print(f"Wrote {args.output} ({len(report.lines)} lines)")


if __name__ == "__main__":
    main()
