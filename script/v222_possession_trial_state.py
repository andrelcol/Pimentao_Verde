#!/usr/bin/env python3
"""Possession trial state machine (frozen definitions).

States are observable; washout=15; outcome window=15; possession ball_dist=2.5.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from v222_possession_trial_ledger import possession_id as make_possession_id

POSSESSION_BALL_DIST_M = 2.5
POSSESSION_END_DIST_M = 4.0
OUTCOME_WINDOW_CYCLES = 15
WASHOUT_CYCLES = 15
FLICKER_GAP_MAX = 2


class TrialState(str, Enum):
    IDLE = "IDLE"
    P9_POSSESSION_ARMED = "P9_POSSESSION_ARMED"
    TRIAL_ENROLLED = "TRIAL_ENROLLED"
    OUTCOME_WINDOW = "OUTCOME_WINDOW"
    WASHOUT = "WASHOUT"
    READY_FOR_NEXT_POSSESSION = "READY_FOR_NEXT_POSSESSION"


@dataclass
class Transition:
    cycle: int
    from_state: str
    to_state: str
    reason: str


@dataclass
class PossessionTrialSM:
    run_id: str
    match_id: str
    state: TrialState = TrialState.IDLE
    poss_start_cycle: Optional[int] = None
    possession_id: Optional[str] = None
    enrolled: bool = False
    trial_index: Optional[int] = None
    assigned_arm: Optional[str] = None
    eligible_cycle: Optional[int] = None
    runner_unum: Optional[int] = None
    target: Optional[Dict[str, float]] = None
    outcome_end_cycle: Optional[int] = None
    washout_end_cycle: Optional[int] = None
    possession_end_cycle: Optional[int] = None
    last_in_possession_cycle: Optional[int] = None
    transitions: List[Transition] = field(default_factory=list)
    censored: bool = False
    censor_reason: str = ""

    def _go(self, cycle: int, new_state: TrialState, reason: str) -> None:
        if new_state == self.state:
            return
        self.transitions.append(
            Transition(cycle, self.state.value, new_state.value, reason)
        )
        self.state = new_state

    def on_cycle(
        self,
        *,
        cycle: int,
        play_on: bool,
        ball_dist_to_p9: float,
        ball_nearer_opponent: bool,
        carrier_unum: Optional[int],
        half_boundary: bool = False,
        time_over: bool = False,
        referee_restart: bool = False,
    ) -> None:
        if time_over or half_boundary:
            self._censor(cycle, "halftime" if half_boundary else "time_over")
            return
        if referee_restart or not play_on:
            if self.state in (
                TrialState.P9_POSSESSION_ARMED,
                TrialState.TRIAL_ENROLLED,
                TrialState.OUTCOME_WINDOW,
            ):
                self._end_possession(cycle, "referee_restart_or_not_play_on")
            return

        in_poss = ball_dist_to_p9 <= POSSESSION_BALL_DIST_M and (
            carrier_unum is None or carrier_unum == 9
        )
        lost = (
            ball_dist_to_p9 > POSSESSION_END_DIST_M and ball_nearer_opponent
        ) or (carrier_unum is not None and carrier_unum != 9)

        if self.state == TrialState.WASHOUT:
            if self.washout_end_cycle is not None and cycle > self.washout_end_cycle:
                self._go(cycle, TrialState.READY_FOR_NEXT_POSSESSION, "washout_complete")
            return

        if self.state == TrialState.READY_FOR_NEXT_POSSESSION:
            if in_poss:
                self._start_possession(cycle)
            return

        if self.state == TrialState.IDLE:
            if in_poss:
                self._start_possession(cycle)
            return

        if self.state == TrialState.P9_POSSESSION_ARMED:
            if in_poss:
                self.last_in_possession_cycle = cycle
            elif lost:
                # flicker merge: if gap small, keep armed
                if (
                    self.last_in_possession_cycle is not None
                    and cycle - self.last_in_possession_cycle <= FLICKER_GAP_MAX
                ):
                    return
                self._go(cycle, TrialState.IDLE, "possession_ended_no_enroll")
                self._reset_possession()
            return

        if self.state in (TrialState.TRIAL_ENROLLED, TrialState.OUTCOME_WINDOW):
            if self.state == TrialState.TRIAL_ENROLLED:
                self._go(cycle, TrialState.OUTCOME_WINDOW, "enter_outcome_window")
            if in_poss:
                self.last_in_possession_cycle = cycle
            if lost and self.possession_end_cycle is None:
                self.possession_end_cycle = cycle
            assert self.eligible_cycle is not None
            window_end = self.eligible_cycle + OUTCOME_WINDOW_CYCLES
            self.outcome_end_cycle = window_end
            if cycle > window_end and self.possession_end_cycle is not None:
                self._enter_washout(cycle)
            elif cycle > window_end and lost:
                self.possession_end_cycle = self.possession_end_cycle or cycle
                self._enter_washout(cycle)
            return

    def _start_possession(self, cycle: int) -> None:
        self.poss_start_cycle = cycle
        self.possession_id = make_possession_id(self.run_id, self.match_id, cycle)
        self.enrolled = False
        self.trial_index = None
        self.assigned_arm = None
        self.eligible_cycle = None
        self.runner_unum = None
        self.target = None
        self.outcome_end_cycle = None
        self.washout_end_cycle = None
        self.possession_end_cycle = None
        self.last_in_possession_cycle = cycle
        self.censored = False
        self.censor_reason = ""
        self._go(cycle, TrialState.P9_POSSESSION_ARMED, "possession_start")

    def _reset_possession(self) -> None:
        self.poss_start_cycle = None
        self.possession_id = None
        self.enrolled = False
        self.last_in_possession_cycle = None

    def _enter_washout(self, cycle: int) -> None:
        assert self.eligible_cycle is not None
        window_end = self.eligible_cycle + OUTCOME_WINDOW_CYCLES
        poss_end = self.possession_end_cycle if self.possession_end_cycle is not None else cycle
        start = max(poss_end, window_end)
        self.washout_end_cycle = start + WASHOUT_CYCLES
        self._go(cycle, TrialState.WASHOUT, "enter_washout")

    def _end_possession(self, cycle: int, reason: str) -> None:
        if self.enrolled and self.state in (
            TrialState.TRIAL_ENROLLED,
            TrialState.OUTCOME_WINDOW,
        ):
            self.possession_end_cycle = cycle
            self._enter_washout(cycle)
            if reason in ("halftime", "time_over"):
                self.censored = True
                self.censor_reason = reason
        else:
            self._go(cycle, TrialState.IDLE, reason)
            self._reset_possession()

    def _censor(self, cycle: int, reason: str) -> None:
        if self.enrolled:
            self.censored = True
            self.censor_reason = reason
            self.possession_end_cycle = self.possession_end_cycle or cycle
            if self.state != TrialState.WASHOUT:
                self._enter_washout(cycle)
        else:
            self._go(cycle, TrialState.IDLE, reason)
            self._reset_possession()

    def can_enroll(self) -> bool:
        return (
            self.state == TrialState.P9_POSSESSION_ARMED
            and not self.enrolled
            and self.possession_id is not None
        )

    def mark_enrolled(
        self,
        *,
        cycle: int,
        trial_index: int,
        assigned_arm: str,
        runner_unum: int,
        target: Dict[str, float],
    ) -> None:
        if not self.can_enroll():
            raise RuntimeError(f"cannot enroll in state {self.state}")
        self.enrolled = True
        self.trial_index = trial_index
        self.assigned_arm = assigned_arm
        self.eligible_cycle = cycle
        self.runner_unum = runner_unum
        self.target = target
        self.outcome_end_cycle = cycle + OUTCOME_WINDOW_CYCLES
        self._go(cycle, TrialState.TRIAL_ENROLLED, "trial_enrolled")

    def snapshot(self) -> Dict[str, Any]:
        return {
            "state": self.state.value,
            "possession_id": self.possession_id,
            "poss_start_cycle": self.poss_start_cycle,
            "enrolled": self.enrolled,
            "trial_index": self.trial_index,
            "assigned_arm": self.assigned_arm,
            "eligible_cycle": self.eligible_cycle,
            "outcome_end_cycle": self.outcome_end_cycle,
            "washout_end_cycle": self.washout_end_cycle,
            "possession_end_cycle": self.possession_end_cycle,
            "censored": self.censored,
            "censor_reason": self.censor_reason,
            "transitions": [
                {
                    "cycle": t.cycle,
                    "from": t.from_state,
                    "to": t.to_state,
                    "reason": t.reason,
                }
                for t in self.transitions
            ],
        }
