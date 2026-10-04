// -*-c++-*-
/*!
  \file c3_hybrid_shadow.h
  \brief Pure C3 hybrid shadow evaluator (POD WorldView in / Decision out).
  Never mutates agent state. Replay-safe.
*/
#ifndef C3_HYBRID_SHADOW_H
#define C3_HYBRID_SHADOW_H

#include <rcsc/geom/vector_2d.h>

#include <string>
#include <vector>

namespace rcsc {
class WorldModel;
class PlayerAgent;
}

namespace C3HybridShadow {

struct PlayerView {
    int unum = -1;
    rcsc::Vector2D pos;
    rcsc::Vector2D vel;
    double body_deg = 0.0;
    int pos_count = 0;
    int vel_count = 0;
    int body_count = 0;
    bool ghost = false;
    bool valid = false;
    double confidence = 0.0;
    int age_cycles = 0;
    bool goalie = false;
    rcsc::Vector2D home_pos;
    bool home_valid = false;
};

struct C3WorldView {
    std::string playmode = "play_on";
    bool our_ball = true;
    int self_unum = 9;
    int evaluation_index_in_possession = 0;
    std::string possession_id;
    int cycle = 0;
    int stopped_cycle = 0;
    double attack_direction = 1.0;
    double offside_line_x = 0.0;
    rcsc::Vector2D ball_pos;
    rcsc::Vector2D ball_vel;
    int ball_pos_count = 0;
    int ball_vel_count = 0;
    bool ball_ghost = false;
    PlayerView p9;
    bool p9_kickable = false;
    bool p9_is_carrier = false;
    PlayerView runner10;
    PlayerView runner11;
    std::vector<PlayerView> teammates; // all 1..11 present
    std::vector<PlayerView> opponents; // perceived complete, deterministic order by unum then index
};

struct C3CandidateTrace {
    std::string candidate_id;
    int runner_unum = 0;
    int generation_index = 0;
    rcsc::Vector2D target;
    std::string generation_reason = "reachable_lattice";
    std::string stage;
    bool full_utility = false;
    bool safety_pass = false;
    double race_margin = 0;
    double clearance = 0;
    double runner_eta = 0;
    double gain_x = 0;
    double onside_margin = 0;
    double team_sep = 0;
    double home_disp = 0;
    double recovery_eta = 0;
    int players_ahead = 0;
    bool open_corridor = false;
};

struct C3Decision {
    std::string decision; // OUTLET_AVAILABLE | NO_SUPPORT_REGION | NOT_ELIGIBLE
    std::string not_eligible_reason;
    int selected_runner = -1;
    rcsc::Vector2D selected_target;
    bool has_target = false;
    std::string classification;
    std::string selection_reason;
    std::string carrier_fallback_class;
    std::string empty_reason_10;
    std::string empty_reason_11;
    int funnel_raw[2] = {0, 0};
    int funnel_util[2] = {0, 0};
    int funnel_safe[2] = {0, 0};
    int elapsed_usec = 0;
    bool budget_exhausted = false;
    // best utility components when selected / diagnostic
    double race_margin = 0;
    double clearance = 0;
    double runner_eta = 0;
    double gain_x = 0;
    double onside_margin = 0;
    double home_disp = 0;
    double recovery_eta = 0;
    int players_ahead = 0;
    bool open_corridor = false;
    std::vector<std::string> safety_failed_gates;
    std::string selected_candidate_id;
    int selected_generation_index = -1;
    std::vector<C3CandidateTrace> candidate_traces; // optional, filled when trace=true
};

//! Pure evaluate. Never mutates agent. Deterministic.
C3Decision evaluateC3HybridDecision( const C3WorldView & view,
                                     bool fill_candidate_traces = false );

//! Build view from perceived WorldModel (runtime path).
C3WorldView buildViewFromWorldModel( const rcsc::WorldModel & wm,
                                     int eval_index_in_possession,
                                     const std::string & possession_id );

//! Build view from a logged c3_hybrid_shadow JSON object (rapidjson Document as string).
//! Returns false if schema insufficient.
bool buildViewFromDumpJson( const char * json,
                            C3WorldView & out,
                            std::string & error );

//! Serialize decision+view dump line (full double precision).
std::string serializeShadowEvent( const C3WorldView & view,
                                  const C3Decision & dec );

//! Call once per cycle from sample_player. No-op when flags false.
void onCycle( rcsc::PlayerAgent * agent );

} // namespace C3HybridShadow

#endif
