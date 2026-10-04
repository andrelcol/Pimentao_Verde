// -*-c++-*-
/*!
  \file p9_pressure_relief_touch_k0.h
  \brief K0 one-cycle controlled-touch: pure evaluator + optional apply latch.
  Evaluator (evaluateP9PressureReliefTouchK0) never actuates.
  tryApply may call Body_KickOneStep only when Use flag is true.
*/
#ifndef P9_PRESSURE_RELIEF_TOUCH_K0_H
#define P9_PRESSURE_RELIEF_TOUCH_K0_H

#include <rcsc/geom/vector_2d.h>

#include <string>
#include <vector>

namespace rcsc {
class WorldModel;
class PlayerAgent;
}

namespace P9PressureReliefTouchK0 {

//! Possession-episode latch state (apply suppression only; never chooses commands).
struct EpisodeState {
    bool active = false;
    std::string episode_id;
    bool k0_already_applied = false;
    int applied_cycle = -1;
    std::string touch_id;
    int start_cycle = -1;
    int last_our_team_ball_cycle = -1;
};

//! Pure episode step (testable). Returns true if episode ended this cycle.
//! End uses V222-compatible geometry: !play_on | opp_kickable |
//! (ball_dist > 4 && nearer_opponent). Does not end on !p9_kickable alone.
bool updatePossessionEpisode( EpisodeState & st,
                              int cycle,
                              bool play_on,
                              bool p9_kickable,
                              double ball_dist_to_p9,
                              bool ball_nearer_opponent,
                              bool opp_kickable,
                              const std::string & match_tag );
struct PlayerSnap {
    int unum = -1;
    rcsc::Vector2D pos;
    rcsc::Vector2D vel;
    double body_deg = 0.0;
    bool ghost = false;
    bool valid = true;
};

struct K0WorldSnap {
    std::string playmode = "play_on";
    int cycle = 0;
    int self_unum = 9;
    std::string possession_id;
    double attack_direction = 1.0; // +x
    rcsc::Vector2D ball_pos;
    rcsc::Vector2D ball_vel;
    PlayerSnap p9;
    bool p9_kickable = false;
    bool p9_is_carrier = false;
    std::vector<PlayerSnap> teammates;
    std::vector<PlayerSnap> opponents;
    // Upstream decisions (inputs, not mutated)
    std::string c3_decision; // NO_SUPPORT_REGION | OUTLET_AVAILABLE | NOT_ELIGIBLE | ""
    std::string carrier_fallback_class; // LATERAL_ESCAPE | CONTROLLED_DRIBBLE | SAFE_BACK_PASS | ...
    bool priority_shoot = false;
    bool priority_pass = false;
    double kickable_area = 1.085;
    double kick_power_rate = 0.027;
    double player_size = 0.3;
    double kickable_margin = 0.7;
    double player_decay = 0.4;
    double control_margin = 0.16275;
    double krate_scale = 1.0;
};

struct K0Decision {
    bool evaluated = false;
    bool eligible = false;
    std::string exclusion_reason; // primary; empty if eligible
    std::vector<std::string> exclusions;
    std::string relief_class; // CONTROLLED_DRIBBLE | LATERAL_ESCAPE
    std::string candidate_id;
    double direction_deg = 0.0;
    rcsc::Vector2D geometric_target;
    rcsc::Vector2D touch_target;
    double requested_first_speed = 0.0;
    double kick_power = 0.0;
    double max_speed_along_dir = 0.0;
    rcsc::Vector2D predicted_self_position_t1;
    rcsc::Vector2D predicted_ball_position_t1;
    double predicted_self_ball_distance_t1 = 0.0;
    double raw_kickable_reserve = 0.0;
    double required_control_margin = 0.0;
    double net_control_reserve = 0.0;
    double closest_opponent_distance_t0 = 0.0;
    double closest_opponent_distance_t1 = 0.0;
    double opponent_race_margin = 0.0;
    double projected_progress = 0.0;
    double projected_pressure_delta = 0.0;
    double field_boundary_margin = 0.0;
    int runtime_us = 0;
    std::string shadow_status; // K0_SHADOW_ELIGIBLE | K0_SHADOW_EXCLUDED | K0_NOT_EVALUATED
    bool k0_applied = false;
    std::string not_taking_decision_reason;
    std::string actuation_status; // K0_APPLIED | K0_EXECUTION_FAILED | K0_BLOCKED_ALREADY_APPLIED | ""
};

//! Pure evaluate. Never mutates agent / never kicks / never setIntention.
K0Decision evaluateP9PressureReliefTouchK0( const K0WorldSnap & snap );

//! Build snap from WorldModel + upstream C3/priority bits.
K0WorldSnap buildSnapFromWorldModel( const rcsc::WorldModel & wm,
                                     const std::string & c3_decision,
                                     const std::string & carrier_fallback_class,
                                     bool priority_shoot,
                                     bool priority_pass,
                                     const std::string & possession_id );

//! Build snap from a logged JSON dump (c3_hybrid_shadow or k0_shadow).
bool buildSnapFromDumpJson( const char * json,
                            K0WorldSnap & out,
                            std::string & error );

//! Serialize shadow event (hex doubles).
std::string serializeShadowEvent( const K0WorldSnap & snap,
                                  const K0Decision & dec,
                                  const char * normal_body_command,
                                  const char * chain_category,
                                  bool intention_before,
                                  bool intention_after,
                                  const char * intention_type );

//! Shadow-only hook: evaluate+log, never actuate.
void shadowMaybeLog( rcsc::PlayerAgent * agent,
                     const char * chain_category,
                     const char * why_k0_not_owning );

//! Per-cycle episode update + pending t+1 outcome logging (P9 only).
void onCycle( rcsc::PlayerAgent * agent );

//! If Use flag and eligible and latch open: execute frozen Body_KickOneStep plan.
//! Returns true iff K0 owned the body command this cycle (successful kick).
bool tryApply( rcsc::PlayerAgent * agent,
               const char * chain_category );

//! K0 V2.1.2 actuation: V1 candidate + V212 SAFE → one Body_KickOneStep per episode.
//! Latch only after execute() success. Never setIntention.
bool tryApplyV212( rcsc::PlayerAgent * agent,
                   const char * chain_category );

//! Stratified randomized pilot: enroll first SAFE, apply only if TREATMENT_APPLY.
//! Returns true only when treatment owns the body this cycle.
bool tryRandomizedPilotV212( rcsc::PlayerAgent * agent,
                             const char * chain_category );

const EpisodeState & episodeState();

} // namespace P9PressureReliefTouchK0

#endif
