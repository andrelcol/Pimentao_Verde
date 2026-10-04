# Body_Dribble primitive semantics (D0 audit)

**Verdict contribution:** `D0_ACTUATION_SEMANTICS_CONFLICT`  
**Frozen plan under audit:** `Body_Dribble(target, 1.0, 0.6*maxPower, dash_count=2, dodge=true)`  
**Claim under test:** “emit one dribble decision; next cycle returns to normal Shoot/Pass/Move tree.”

## Sources

| File | Role |
|------|------|
| `src/basic_actions/body_dribble2008.cpp` | `Body_Dribble2008::execute` / `doKickDashes` / `doKickTurnsDashes` |
| `src/basic_actions/intention_dribble2008.{h,cpp}` | `IntentionDribble2008` queue |
| `src/sample_player.cpp` | `doPreprocess` order: shoot → **`doIntention()`** → force kick |
| `lib/rcsc/player/player_agent.cpp` | `PlayerAgent::doIntention()` |

(Project copies under `src/basic_actions/` are the linked agent sources.)

---

## Q1 — One command this cycle, or persistent intention?

**Persistent intention.** On the successful kick→dash path, `doKickDashes` always registers `IntentionDribble2008` with `dash_count` remaining dashes:

```1069:1077:src/basic_actions/body_dribble2008.cpp
    // register intention
    agent->setIntention
        ( new IntentionDribble2008( target_point,
                                    M_dist_thr,
                                    0, // zero turn
                                    dash_count,
                                    std::fabs( dash_power ),
                                    ( dash_power < 0.0 ), // back_dash
                                    wm.time() ) );
```

Similar `setIntention` sites: `doKickTurnsDash` (~639), `doKickTurnsDashes` (~859), `doKickDashesWithBall` (~1302).

Current-cycle effect: `agent->doKick(...)` for the first kick. Remaining dashes are **not** finished this cycle; they are queued in the intention.

Therefore `Body_Dribble(..., dash_count=2, ...)` does **not** mean “two dashes this cycle and done.” It means kick now + install a queue with **2 dash steps** for later cycles.

---

## Q2 — How many cycles can intention retain control?

`IntentionDribble2008` holds `M_turn_step` and `M_dash_step`. It is unfinished while `M_turn_step + M_dash_step != 0` and consecutive-cycle / reach / pass-request cancel conditions fail:

```62:100:src/basic_actions/intention_dribble2008.cpp
bool
IntentionDribble2008::finished( const PlayerAgent* agent )
{
    if ( M_turn_step + M_dash_step == 0 )
        return true;
    if ( M_last_execute_time.cycle() + 1 != agent->world().time().cycle() )
        return true;
    // ... reach target / heard pass request ...
    return false;
}
```

For the common `doKickDashes` path with `dash_count=2`, `n_turn=0`, `n_dash=2`: after the kick cycle, **up to 2 subsequent cycles** execute dashes via intention (unless cancelled by opponent interference, ball out, reach, non-consecutive time, or pass request).

---

## Q3 — Next cycle: normal tree before or after intention?

In `SamplePlayer::doPreprocess` (kickable PlayOn):

```860:875:src/sample_player.cpp
    if ( doShoot() )
    {
        ...
        return true;
    }
    if ( this->doIntention() )
    {
        dlog.addText( Logger::TEAM,
                      __FILE__": do queued intention" );
        return true;
    }
```

Order:

1. Planned second-step shoot / **`doShoot()`**  
2. **`doIntention()`** — if true, **returns before role**  
3. Force kick / heard pass  
4. Only if preprocess returns false → `RolePlayer::doKick` (chain, passes, `Bhv_BasicOffensiveKick`)

So: **shoot is re-evaluated before intention**; **pass/chain/move are not**, if the intention executes successfully.

`PlayerAgent::doIntention()`:

```3392:3405:lib/rcsc/player/player_agent.cpp
bool
PlayerAgent::doIntention()
{
    if ( M_impl->intention_ )
    {
        if ( M_impl->intention_->finished( this ) )
        {
            M_impl->intention_.reset();
            return false;
        }
        return M_impl->intention_->execute( this );
    }
    return false;
}
```

---

## Q4 — Can intention block a new pass (or other non-shoot) opportunity?

**Yes.** If `IntentionDribble2008::execute` returns true, preprocess returns true and **`RolePlayer::doKick` never runs**, so chain pass, basic offensive pass, and normal move selection are skipped for that cycle.

Shoot remains protected (evaluated first). Pass/hold/clear/chain dribble are not.

Cancel paths that may clear the queue early: opponent interference (`checkOpponent`), ball about to leave pitch, reach near target, heard pass request, non-consecutive cycle, empty queue.

---

## Q5 — Existing one-decision / one-cycle carry options?

Already available in-tree (description only — **not implemented in this task**):

| Option | One-cycle? | Notes |
|--------|------------|-------|
| `Body_KickOneStep` | Yes (kick only; no IntentionDribble from this call) | Used by chain dribble first kick / force kick; not the frozen D0 API |
| `Body_HoldBall` / `Body_HoldBall2008` | Yes | Hold, not carry |
| `Body_Dribble` with `dash_count=1` | **Still installs intention** with 1 remaining dash | Does **not** restore full tree next cycle; still contradicts D0 “normal next cycle” for pass/chain |
| Clear intention immediately after `Body_Dribble` | Would break planned dashes; not an existing clean API contract | Not acceptable silent fix |
| New kick-only carry primitive | Would satisfy one-cycle | **Forbidden in this task** |

There is **no** existing `Body_Dribble` call pattern with `dash_count=2` that both (a) matches the frozen D0 parameters and (b) guarantees next-cycle return to the full Shoot/Pass/Move tree.

---

## Conflict with frozen D0 wording

Frozen design / implementation plan state:

- Prefer minimal causal attribution: one action, next cycle normal.  
- Planned actuation: `Body_Dribble(target, 1.0, maxDashPower*0.6, dash_count=2, dodge=true)`.

These conflict:

| Frozen claim | Actual `Body_Dribble` semantics |
|--------------|----------------------------------|
| One decision; next cycle normal | Installs `IntentionDribble2008` with `dash_count` dashes |
| Causal single-cycle treatment | Multi-cycle body control via intention |
| Pass tree free next cycle | Pass/chain blocked while intention executes |

**Fail-closed rule applied:** do **not** silently change to `dash_count=1`; do **not** invent a new primitive in this task.

**Verdict:** `D0_ACTUATION_SEMANTICS_CONFLICT`

## Alternatives (describe only)

1. **Re-specify D0** as “kick + at most N intention dashes,” update primary/ITT to account for multi-cycle lock, and keep `Body_Dribble`.  
2. **Re-specify one-cycle carry** using `Body_KickOneStep` (or equivalent kick-only) toward the D0 target — new offline bars / fixtures required.  
3. **Explicit clear-intention-after-plan** policy — new semantics, not in frozen D0.

None of (1)–(3) are implemented here.
