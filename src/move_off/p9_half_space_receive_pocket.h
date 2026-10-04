#ifndef P9_HALF_SPACE_RECEIVE_POCKET_H
#define P9_HALF_SPACE_RECEIVE_POCKET_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

struct P9HalfSpaceReceivePocketDecision {
    bool apply = false;
    bool trigger_matched = false;
    bool assignment_active = false;
    bool assignment_created = false;
    bool released = false;
    bool reached_pocket = false;
    bool p9_off_ball = true;
    bool p9_was_wide = false;
    bool p9_narrowed = false;
    bool possession_grace_active = false;
    bool probable_possession = false;
    bool recent_possession = false;
    bool move_cap_used = false;
    bool move_cap_clamped = false;
    bool target_clamped_by_move_cap = false;
    bool trigger_matched_after_relax = false;
    bool p9_x_range_relaxed = false;
    bool ball_x_range_relaxed = false;
    int recent_possession_age = -1;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D original_target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D clamped_target = rcsc::Vector2D::INVALIDATED;
    const char * skip_reason = "";
    const char * skip_reason_original = "";
    const char * release_reason = "";
    const char * target_lane = "";
    const char * target_source = "";
    const char * possession_status = "";
    const char * ball_lane = "";
    const char * p9_lane_before = "";
    const char * p9_lane_after_target = "";
    double move_dist_from_home = -1.0;
    double move_from_home_before_clamp = -1.0;
    double move_from_home_after_clamp = -1.0;
    double abs_y_before = -1.0;
    double abs_y_target = -1.0;
    double abs_y_reduction = -1.0;
    double pocket_mark_dist = -1.0;
    double ball_x = -1.0;
    int cycles_to_reach_est = -1;
    int hold_cycle_index = 0;
};

struct P9HalfSpaceReceivePocketPublicState {
    bool active = false;
    int anchor_cycle = 0;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    bool reached = false;
    int cycles_to_reach = -1;
    unsigned logged_followup_horizons = 0;
    int receive_cycle = -1;
};

P9HalfSpaceReceivePocketDecision
evaluateP9HalfSpaceReceivePocket( const rcsc::WorldModel & wm,
                                  const rcsc::Vector2D & formation_target );

void
logP9HalfSpaceReceivePocketAudit( const rcsc::WorldModel & wm,
                                  const rcsc::Vector2D & formation_target,
                                  const P9HalfSpaceReceivePocketDecision & decision,
                                  const rcsc::Vector2D & ball_pos );

const P9HalfSpaceReceivePocketPublicState *
p9HalfSpaceReceivePocketPublicState();

void
p9HalfSpaceReceivePocketMarkFollowupLogged( int horizon );

void
p9HalfSpaceReceivePocketNotifyReceive( int cycle );

#endif
