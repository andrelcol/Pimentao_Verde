#include "game_analysis_p9_u10_wing_escape_preference_audit.h"

#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr int HORIZONS[] = { 1, 3, 5, 10 };
constexpr int NUM_HORIZONS = 4;

struct PendingFollow {
    int anchor_cycle = -1;
    int passer_unum = 0;
    rcsc::Vector2D anchor_ball_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D anchor_target_pos = rcsc::Vector2D::INVALIDATED;
    P9U10WingEscapePreferenceAuditInput input;
    struct Snap {
        int cycle = -1;
        bool recorded = false;
        bool possession_kept = false;
        bool lost_possession = false;
        bool trap = false;
        bool stagnant = false;
        bool ball_wing = false;
        bool ball_center_half_space = false;
        bool final_third = false;
        bool inside30 = false;
        int target_points_tested = 0;
        int courses_pushed = 0;
        double ball_dist_to_goal = -1.0;
        double ball_abs_y = -1.0;
        const char * possession_state = "unknown";
        bool ball_in_flight = false;
        bool pass_completed = false;
        bool receiver_kickable = false;
        bool possession_unknown = false;
        bool possession_lost_real = false;
        bool intercept_table_says_lost = false;
        int real_nearest_our_unum = 0;
        int real_nearest_opp_unum = 0;
        double real_nearest_our_dist = -1.0;
        double real_nearest_opp_dist = -1.0;
    } horizons[NUM_HORIZONS];
};

std::vector< PendingFollow > s_pending;

bool
diagReady( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog
           && GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

bool
ourTeamHasBall( const rcsc::WorldModel & wm )
{
    return wm.interceptTable().firstTeammate() <= wm.interceptTable().firstOpponent();
}

double
kickableThreshold()
{
    return rcsc::ServerParam::i().defaultKickableArea() * 0.98;
}

void
nearestPlayersToBall( const rcsc::WorldModel & wm,
                      int * nearest_our_unum,
                      double * nearest_our_dist,
                      int * nearest_opp_unum,
                      double * nearest_opp_dist )
{
    const rcsc::Vector2D ball = wm.ball().pos();
    const double thr = kickableThreshold();
    int best_our = 0;
    double best_our_d = 1.0e10;
    int best_opp = 0;
    double best_opp_d = 1.0e10;

    for ( int u = 1; u <= 11; ++u )
    {
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( u );
        if ( tm && tm->pos().isValid() )
        {
            const double d = tm->pos().dist( ball );
            if ( d < best_our_d )
            {
                best_our_d = d;
                best_our = u;
            }
        }
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( u );
        if ( opp && opp->pos().isValid() )
        {
            const double d = opp->pos().dist( ball );
            if ( d < best_opp_d )
            {
                best_opp_d = d;
                best_opp = u;
            }
        }
    }

    if ( nearest_our_unum )
    {
        *nearest_our_unum = ( best_our_d <= thr ? best_our : 0 );
    }
    if ( nearest_our_dist )
    {
        *nearest_our_dist = best_our_d >= 1.0e9 ? -1.0 : best_our_d;
    }
    if ( nearest_opp_unum )
    {
        *nearest_opp_unum = ( best_opp_d <= thr ? best_opp : 0 );
    }
    if ( nearest_opp_dist )
    {
        *nearest_opp_dist = best_opp_d >= 1.0e9 ? -1.0 : best_opp_d;
    }
}

void
classifyRealPossession( const rcsc::WorldModel & wm,
                        const PendingFollow & follow,
                        PendingFollow::Snap & s )
{
    int our_u = 0;
    int opp_u = 0;
    double our_d = -1.0;
    double opp_d = -1.0;
    nearestPlayersToBall( wm, &our_u, &our_d, &opp_u, &opp_d );
    s.real_nearest_our_unum = our_u;
    s.real_nearest_opp_unum = opp_u;
    s.real_nearest_our_dist = our_d;
    s.real_nearest_opp_dist = opp_d;
    s.intercept_table_says_lost = ! ourTeamHasBall( wm );

    const double ball_speed = wm.ball().vel().r();
    const bool receiver_kickable = ( our_u == 10 );
    const bool passer_kickable = ( our_u == follow.passer_unum );
    const bool teammate_kickable = ( our_u > 0 && our_u != follow.passer_unum );
    const bool opponent_kickable = ( opp_u > 0
                                     && ( our_u == 0 || opp_d + 0.05 < our_d ) );

    s.receiver_kickable = receiver_kickable;
    s.ball_in_flight = ( ball_speed > 0.25
                         && ! passer_kickable
                         && ! receiver_kickable
                         && ! teammate_kickable
                         && ! opponent_kickable );

    if ( receiver_kickable )
    {
        s.possession_state = "receiver_kickable";
        s.pass_completed = true;
        s.possession_kept = true;
        s.lost_possession = false;
        s.possession_lost_real = false;
        s.possession_unknown = false;
        return;
    }

    if ( teammate_kickable )
    {
        s.possession_state = "pass_completed";
        s.pass_completed = true;
        s.possession_kept = true;
        s.lost_possession = false;
        s.possession_lost_real = false;
        s.possession_unknown = false;
        return;
    }

    if ( opponent_kickable )
    {
        s.possession_state = "possession_lost_real";
        s.possession_lost_real = true;
        s.possession_kept = false;
        s.lost_possession = true;
        s.possession_unknown = false;
        return;
    }

    if ( passer_kickable )
    {
        s.possession_state = "retained_by_passer";
        s.possession_kept = true;
        s.lost_possession = false;
        s.possession_lost_real = false;
        s.possession_unknown = false;
        return;
    }

    if ( s.ball_in_flight )
    {
        s.possession_state = "ball_in_flight";
        s.possession_kept = true;
        s.lost_possession = false;
        s.possession_lost_real = false;
        s.possession_unknown = false;
        return;
    }

    if ( s.intercept_table_says_lost )
    {
        s.possession_state = "possession_lost_real";
        s.possession_lost_real = true;
        s.possession_kept = false;
        s.lost_possession = true;
        s.possession_unknown = false;
        return;
    }

    s.possession_state = "possession_unknown";
    s.possession_unknown = true;
    s.possession_kept = false;
    s.lost_possession = false;
    s.possession_lost_real = false;
}

bool
isStagnant( const rcsc::WorldModel & wm, const double anchor_dist )
{
    const double ball_dist = gameAnalysisDistToGoal( wm, wm.ball().pos() );
    return ball_dist >= anchor_dist - 1.0;
}

bool
isTrap( const rcsc::WorldModel & wm )
{
    const rcsc::Vector2D ball = wm.ball().pos();
    const double dist = gameAnalysisDistToGoal( wm, ball );
    if ( dist <= 35.0 || dist > 60.0 )
    {
        return false;
    }
    return std::strcmp( gameAnalysisAttackLaneFromPos( ball ), "wing" ) == 0
           || ball.absY() >= 15.0;
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & w,
           const char * key,
           const rcsc::Vector2D & v )
{
    w.Key( key );
    w.StartObject();
    w.Key( "x" ); w.Double( v.x );
    w.Key( "y" ); w.Double( v.y );
    w.EndObject();
}

void
writeHorizon( rapidjson::Writer< rapidjson::StringBuffer > & w,
              const char * key,
              const PendingFollow::Snap & s )
{
    w.Key( key );
    w.StartObject();
    w.Key( "cycle" ); w.Int( s.cycle );
    w.Key( "possession_kept" ); w.Bool( s.possession_kept );
    w.Key( "lost_possession" ); w.Bool( s.lost_possession );
    w.Key( "trap" ); w.Bool( s.trap );
    w.Key( "stagnant" ); w.Bool( s.stagnant );
    w.Key( "ball_wing" ); w.Bool( s.ball_wing );
    w.Key( "ball_center_half_space" ); w.Bool( s.ball_center_half_space );
    w.Key( "final_third" ); w.Bool( s.final_third );
    w.Key( "inside30" ); w.Bool( s.inside30 );
    w.Key( "target_points_tested" ); w.Int( s.target_points_tested );
    w.Key( "courses_pushed" ); w.Int( s.courses_pushed );
    if ( s.ball_dist_to_goal >= 0.0 )
    {
        w.Key( "ball_dist_to_goal" ); w.Double( s.ball_dist_to_goal );
    }
    if ( s.ball_abs_y >= 0.0 )
    {
        w.Key( "ball_abs_y" ); w.Double( s.ball_abs_y );
    }
    w.Key( "possession_state" );
    w.String( s.possession_state ? s.possession_state : "unknown" );
    w.Key( "ball_in_flight" ); w.Bool( s.ball_in_flight );
    w.Key( "pass_completed" ); w.Bool( s.pass_completed );
    w.Key( "receiver_kickable" ); w.Bool( s.receiver_kickable );
    w.Key( "possession_unknown" ); w.Bool( s.possession_unknown );
    w.Key( "possession_lost_real" ); w.Bool( s.possession_lost_real );
    w.Key( "intercept_table_says_lost" ); w.Bool( s.intercept_table_says_lost );
    w.Key( "real_nearest_our_unum" ); w.Int( s.real_nearest_our_unum );
    w.Key( "real_nearest_opp_unum" ); w.Int( s.real_nearest_opp_unum );
    if ( s.real_nearest_our_dist >= 0.0 )
    {
        w.Key( "real_nearest_our_dist" ); w.Double( s.real_nearest_our_dist );
    }
    if ( s.real_nearest_opp_dist >= 0.0 )
    {
        w.Key( "real_nearest_opp_dist" ); w.Double( s.real_nearest_opp_dist );
    }
    w.EndObject();
}

void
writeRuntimeFlags( rapidjson::Writer< rapidjson::StringBuffer > & w )
{
    const OffensiveMoveSetting * off = Setting::i()->mOffensiveMove;
    w.Key( "runtime_flags" );
    w.StartObject();
    w.Key( "UseP9U10WingEscapePreference" );
    w.Bool( off && off->mUseP9U10WingEscapePreference );
    w.Key( "P9U10WingEscapePreferenceMaxBonus" );
    w.Double( off ? off->mP9U10WingEscapePreferenceMaxBonus : 0.0 );
    w.Key( "P9U10WingEscapePreferenceMaxGap" );
    w.Double( off ? off->mP9U10WingEscapePreferenceMaxGap : 0.0 );
    w.Key( "P9U10WingEscapePreferenceMinU10MarkDist" );
    w.Double( off ? off->mP9U10WingEscapePreferenceMinU10MarkDist : 0.0 );
    w.Key( "P9U10WingEscapePreferenceRequireSafe" );
    w.Bool( off && off->mP9U10WingEscapePreferenceRequireSafe );
    w.Key( "P9U10WingEscapePreferenceRequireSelectedWingDribble" );
    w.Bool( off && off->mP9U10WingEscapePreferenceRequireSelectedWingDribble );
    w.Key( "P9U10WingEscapePreferenceRequirePresupportOrIsolation" );
    w.Bool( off && off->mP9U10WingEscapePreferenceRequirePresupportOrIsolation );
    w.Key( "P9U10WingEscapePreferenceRequireTargetHalfSpaceOrCenter" );
    w.Bool( off && off->mP9U10WingEscapePreferenceRequireTargetHalfSpaceOrCenter );
    w.Key( "P9U10WingEscapePreferenceBlockBackwardPass" );
    w.Bool( off && off->mP9U10WingEscapePreferenceBlockBackwardPass );
    w.Key( "P9U10WingEscapePreferenceMinForwardDx" );
    w.Double( off ? off->mP9U10WingEscapePreferenceMinForwardDx : 0.0 );
    w.Key( "P9U10WingEscapePreferenceRequireBallTowardTarget" );
    w.Bool( off && off->mP9U10WingEscapePreferenceRequireBallTowardTarget );
    w.Key( "P9U10WingEscapePreferenceRequireSmartKickSuccess" );
    w.Bool( off && off->mP9U10WingEscapePreferenceRequireSmartKickSuccess );
    w.Key( "P9U10WingEscapePreferenceMaxReceiverCycle" );
    w.Int( off ? off->mP9U10WingEscapePreferenceMaxReceiverCycle : 0 );
    w.Key( "P9U10WingEscapePreferenceMaxPassAngleAbs" );
    w.Double( off ? off->mP9U10WingEscapePreferenceMaxPassAngleAbs : 0.0 );
    w.Key( "P9U10WingEscapePreferenceMinCarrierOpponentDist" );
    w.Double( off ? off->mP9U10WingEscapePreferenceMinCarrierOpponentDist : 0.0 );
    w.EndObject();
}

void
flushEvent( const rcsc::WorldModel & wm,
            const P9U10WingEscapePreferenceAuditInput & in,
            PendingFollow * follow )
{
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > w( buffer );
    w.StartObject();
    w.Key( "type" ); w.String( "p9_u10_wing_escape_preference_audit" );
    w.Key( "cycle" ); w.Int( wm.time().cycle() );
    w.Key( "unum" ); w.Int( wm.self().unum() );
    w.Key( "enabled" ); w.Bool( in.enabled );
    w.Key( "context_eligible" ); w.Bool( in.context_eligible );
    w.Key( "bonus_applied" ); w.Bool( in.bonus_applied );
    w.Key( "flipped_to_p9_u10" ); w.Bool( in.flipped_to_p9_u10 );
    w.Key( "rejected_reason_if_no_bonus" );
    w.String( in.rejected_reason ? in.rejected_reason : "" );
    if ( in.p9_pos.isValid() ) writeVec2( w, "p9_pos", in.p9_pos );
    if ( in.u10_pos.isValid() ) writeVec2( w, "u10_pos", in.u10_pos );
    if ( in.target_pos.isValid() ) writeVec2( w, "target_pos", in.target_pos );
    w.Key( "selected_before_type" );
    w.String( in.selected_before_type ? in.selected_before_type : "" );
    if ( in.selected_before_target.isValid() )
    {
        writeVec2( w, "selected_before_target", in.selected_before_target );
    }
    w.Key( "selected_before_score" ); w.Double( in.selected_before_score );
    w.Key( "p9_u10_score_before" ); w.Double( in.p9_u10_score_before );
    w.Key( "score_gap_before" ); w.Double( in.score_gap_before );
    w.Key( "ball_x_gap" ); w.Double( in.ball_x_gap );
    w.Key( "bonus_applied_value" ); w.Double( in.bonus_value );
    w.Key( "p9_u10_score_after" ); w.Double( in.p9_u10_score_after );
    w.Key( "score_gap_after" ); w.Double( in.score_gap_after );
    w.Key( "selected_after_type" );
    w.String( in.selected_after_type ? in.selected_after_type : "" );
    if ( in.selected_after_target.isValid() )
    {
        writeVec2( w, "selected_after_target", in.selected_after_target );
    }
    w.Key( "selected_after_score" ); w.Double( in.selected_after_score );
    w.Key( "u10_mark_dist" ); w.Double( in.u10_mark_dist );
    w.Key( "target_mark_dist" ); w.Double( in.target_mark_dist );
    w.Key( "target_lane" ); w.String( in.target_lane ? in.target_lane : "" );
    w.Key( "p9_lane" ); w.String( in.p9_lane ? in.p9_lane : "" );
    w.Key( "u10_lane" ); w.String( in.u10_lane ? in.u10_lane : "" );
    w.Key( "presupport_active" ); w.Bool( in.presupport_active );
    w.Key( "isolation_context" ); w.Bool( in.isolation_context );
    w.Key( "safe" ); w.Bool( in.safe );
    w.Key( "rank_before" ); w.Int( in.rank_before );
    w.Key( "rank_after" ); w.Int( in.rank_after );
    w.Key( "first_step_candidate_count" ); w.Int( in.first_step_candidate_count );
    w.Key( "physical_gate_passed" ); w.Bool( in.physical_gate_passed );
    w.Key( "blocked_backward_pass" ); w.Bool( in.blocked_backward_pass );
    w.Key( "blocked_ball_not_toward_target" ); w.Bool( in.blocked_ball_not_toward_target );
    w.Key( "blocked_smart_kick_failed" ); w.Bool( in.blocked_smart_kick_failed );
    w.Key( "smart_kick_check_unavailable" ); w.Bool( in.smart_kick_check_unavailable );
    w.Key( "blocked_receiver_cycle" ); w.Bool( in.blocked_receiver_cycle );
    w.Key( "receiver_cycle_unavailable" ); w.Bool( in.receiver_cycle_unavailable );
    w.Key( "blocked_carrier_pressure" ); w.Bool( in.blocked_carrier_pressure );
    if ( in.pass_dx > -1.0e9 )
    {
        w.Key( "pass_dx" ); w.Double( in.pass_dx );
        w.Key( "pass_dy" ); w.Double( in.pass_dy );
    }
    w.Key( "pass_direction_class" );
    w.String( in.pass_direction_class ? in.pass_direction_class : "" );
    w.Key( "predicted_ball_toward_target_1" ); w.Bool( in.predicted_ball_toward_target_1 );
    w.Key( "predicted_ball_toward_target_2" ); w.Bool( in.predicted_ball_toward_target_2 );
    w.Key( "predicted_ball_toward_target_3" ); w.Bool( in.predicted_ball_toward_target_3 );
    w.Key( "smart_kick_simulate_ok" ); w.Bool( in.smart_kick_simulate_ok );
    if ( in.expected_receiver_cycle >= 0 )
    {
        w.Key( "expected_receiver_cycle" ); w.Int( in.expected_receiver_cycle );
    }
    if ( in.nearest_opponent_to_carrier >= 0.0 )
    {
        w.Key( "nearest_opponent_to_carrier" ); w.Double( in.nearest_opponent_to_carrier );
    }
    if ( in.nearest_opponent_to_ball >= 0.0 )
    {
        w.Key( "nearest_opponent_to_ball" ); w.Double( in.nearest_opponent_to_ball );
    }
    writeRuntimeFlags( w );
    if ( follow )
    {
        writeHorizon( w, "followup_after_1", follow->horizons[0] );
        writeHorizon( w, "followup_after_3", follow->horizons[1] );
        writeHorizon( w, "followup_after_5", follow->horizons[2] );
        writeHorizon( w, "followup_after_10", follow->horizons[3] );
    }
    gameAnalysisWriteTrainerContext( w );
    w.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

} // namespace

void
gameAnalysisLogP9U10WingEscapePreferenceAudit( const rcsc::WorldModel & wm,
                                               const P9U10WingEscapePreferenceAuditInput & input )
{
    if ( ! diagReady( wm ) || wm.self().unum() != 9 )
    {
        return;
    }
    flushEvent( wm, input, 0 );
}

void
gameAnalysisRegisterP9U10WingEscapePreferenceFollowup( const rcsc::WorldModel & wm,
                                                     const P9U10WingEscapePreferenceAuditInput & input )
{
    if ( ! diagReady( wm ) || wm.self().unum() != 9 )
    {
        return;
    }
    if ( ! input.context_eligible )
    {
        return;
    }
    PendingFollow p;
    p.anchor_cycle = wm.time().cycle();
    p.passer_unum = wm.self().unum();
    p.anchor_ball_pos = wm.ball().pos();
    p.anchor_target_pos = input.target_pos;
    p.input = input;
    for ( int i = 0; i < NUM_HORIZONS; ++i )
    {
        p.horizons[i].cycle = -1;
    }
    s_pending.push_back( p );
    if ( s_pending.size() > 64 )
    {
        s_pending.erase( s_pending.begin() );
    }
}

void
gameAnalysisProcessP9U10WingEscapePreferenceFollowup( const rcsc::WorldModel & wm )
{
    if ( ! diagReady( wm ) )
    {
        return;
    }
    const int cycle = wm.time().cycle();
    const int self = wm.self().unum();
    const double anchor_dist = gameAnalysisDistToGoal( wm, wm.ball().pos() );
    std::vector< PendingFollow >::iterator it = s_pending.begin();
    while ( it != s_pending.end() )
    {
        if ( it->passer_unum != self )
        {
            ++it;
            continue;
        }
        const int age = cycle - it->anchor_cycle;
        bool done = false;
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            if ( it->horizons[i].recorded || age < HORIZONS[i] )
            {
                continue;
            }
            PendingFollow::Snap & s = it->horizons[i];
            s.cycle = cycle;
            s.recorded = true;
            const rcsc::Vector2D ball = wm.ball().pos();
            classifyRealPossession( wm, *it, s );
            s.trap = isTrap( wm );
            s.stagnant = isStagnant( wm, anchor_dist );
            const char * lane = gameAnalysisAttackLaneFromPos( ball );
            s.ball_wing = lane && std::strcmp( lane, "wing" ) == 0;
            s.ball_center_half_space = lane
                && ( std::strcmp( lane, "center" ) == 0
                     || std::strcmp( lane, "half_space" ) == 0 );
            s.ball_dist_to_goal = gameAnalysisDistToGoal( wm, ball );
            s.ball_abs_y = ball.absY();
            s.final_third = s.ball_dist_to_goal <= 35.0;
            s.inside30 = s.ball_dist_to_goal <= 30.0;
        }
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            if ( ! it->horizons[i].recorded )
            {
                done = false;
                break;
            }
            done = true;
        }
        if ( done )
        {
            flushEvent( wm, it->input, &( *it ) );
            it = s_pending.erase( it );
        }
        else
        {
            ++it;
        }
    }
}
