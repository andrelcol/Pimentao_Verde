#include "game_analysis_wing_support_pass_lane_blocker_audit.h"

#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../chain_action/predict_state.h"
#include "../chain_action/simple_pass_checker_diagnostic.h"
#include "../chain_action/strict_check_pass_generator.h"
#include "../sample_field_evaluator_diagnostic.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/geom/line_2d.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr double REASONABLE_MARK = 3.0;
constexpr double BETTER_BASE_MARGIN = 0.25;
constexpr double MARK_DIST_OK = 5.0;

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
eligibleCarrier( const rcsc::WorldModel & wm )
{
    if ( wm.self().unum() != 9
         || ! wm.self().isKickable()
         || wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        return false;
    }
    const double dist = gameAnalysisDistToGoal( wm, wm.self().pos() );
    if ( dist <= 35.0 || dist >  60.0 )
    {
        return false;
    }
    return std::strcmp( gameAnalysisAttackLaneFromPos( wm.self().pos() ), "wing" ) == 0;
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" ); writer.Double( v.x );
    writer.Key( "y" ); writer.Double( v.y );
    writer.EndObject();
}

rcsc::Vector2D
towardCenter( const rcsc::Vector2D & pos, const double amount )
{
    if ( std::fabs( pos.y ) < 0.1 )
    {
        return pos;
    }
    const double sign = ( pos.y > 0.0 ? -1.0 : 1.0 );
    return rcsc::Vector2D( pos.x, pos.y + sign * amount );
}

double
ballSpeedForPass( const double distance )
{
    double d = 0.0;
    double v = 1.3;
    while ( d < distance )
    {
        v /= rcsc::ServerParam::i().ballDecay();
        d += v;
    }
    return v;
}

void
buildBetterAltTargets( const rcsc::WorldModel & wm,
                       const rcsc::Vector2D & carrier_pos,
                       const rcsc::Vector2D & receiver_pos,
                       const PredictState & base_state,
                       const int recv_unum,
                       const double gen_base,
                       std::vector< std::pair< const char *, rcsc::Vector2D > > & out )
{
    out.clear();
    std::vector< std::pair< const char *, rcsc::Vector2D > > specs;
    specs.push_back( std::make_pair( "receiver_plus_2m_forward",
                                     rcsc::Vector2D( receiver_pos.x + 2.0, receiver_pos.y ) ) );
    specs.push_back( std::make_pair( "receiver_plus_4m_forward",
                                     rcsc::Vector2D( receiver_pos.x + 4.0, receiver_pos.y ) ) );
    specs.push_back( std::make_pair( "receiver_plus_2m_center",
                                     towardCenter( receiver_pos, 2.0 ) ) );
    specs.push_back( std::make_pair( "receiver_plus_4m_center",
                                     towardCenter( receiver_pos, 4.0 ) ) );
    specs.push_back( std::make_pair( "receiver_plus_2m_diag_forward_center",
                                     towardCenter( rcsc::Vector2D( receiver_pos.x + 2.0,
                                                                   receiver_pos.y ),
                                                   2.0 ) ) );
    specs.push_back( std::make_pair( "receiver_plus_4m_diag_forward_center",
                                     towardCenter( rcsc::Vector2D( receiver_pos.x + 4.0,
                                                                   receiver_pos.y ),
                                                   4.0 ) ) );
  const double half_y = ( carrier_pos.y > 0.0 ? 15.0 : -15.0 );
    specs.push_back( std::make_pair( "half_space_ahead_of_9",
                                     rcsc::Vector2D( carrier_pos.x + 5.0, half_y ) ) );

    for ( std::vector< std::pair< const char *, rcsc::Vector2D > >::const_iterator
              it = specs.begin();
          it != specs.end();
          ++it )
    {
        if ( ! it->second.isValid() )
        {
            continue;
        }
        PredictState post( base_state, 2, recv_unum, it->second );
        SampleFieldEvaluatorComponents ev;
        sampleFieldEvaluatorDecompose( post, wm, ev );
        if ( ev.raw_total > gen_base + BETTER_BASE_MARGIN )
        {
            out.push_back( *it );
        }
    }
}

void
buildReceiverRepositionSpecs( const rcsc::Vector2D & receiver_pos,
                              std::vector< std::pair< const char *, rcsc::Vector2D > > & out )
{
    out.clear();
    out.push_back( std::make_pair( "receiver_current", receiver_pos ) );
    out.push_back( std::make_pair( "recv_hyp_plus_2m_center",
                                   towardCenter( receiver_pos, 2.0 ) ) );
    out.push_back( std::make_pair( "recv_hyp_plus_4m_center",
                                   towardCenter( receiver_pos, 4.0 ) ) );
    out.push_back( std::make_pair( "recv_hyp_plus_2m_forward",
                                   rcsc::Vector2D( receiver_pos.x + 2.0, receiver_pos.y ) ) );
    out.push_back( std::make_pair( "recv_hyp_plus_4m_forward",
                                   rcsc::Vector2D( receiver_pos.x + 4.0, receiver_pos.y ) ) );
    out.push_back( std::make_pair( "recv_hyp_plus_2m_back_center",
                                   towardCenter( rcsc::Vector2D( receiver_pos.x - 2.0,
                                                                 receiver_pos.y ),
                                                 2.0 ) ) );
    out.push_back( std::make_pair( "recv_hyp_plus_4m_back_center",
                                   towardCenter( rcsc::Vector2D( receiver_pos.x - 4.0,
                                                                 receiver_pos.y ),
                                                 4.0 ) ) );
    out.push_back( std::make_pair( "recv_hyp_plus_2m_diag_forward_center",
                                   towardCenter( rcsc::Vector2D( receiver_pos.x + 2.0,
                                                                 receiver_pos.y ),
                                                 2.0 ) ) );
    out.push_back( std::make_pair( "recv_hyp_plus_4m_diag_forward_center",
                                   towardCenter( rcsc::Vector2D( receiver_pos.x + 4.0,
                                                                 receiver_pos.y ),
                                                 4.0 ) ) );
    out.push_back( std::make_pair( "recv_hyp_plus_2m_diag_back_center",
                                   towardCenter( rcsc::Vector2D( receiver_pos.x - 2.0,
                                                                 receiver_pos.y ),
                                                 2.0 ) ) );
}

const char *
classifyBlockage( const rcsc::WorldModel & wm,
                  const SimplePassCheckDiag & simple,
                  const StrictCheckPassGenerator::DryRunResult & strict,
                  const double receiver_mark_dist )
{
    if ( receiver_mark_dist >= 0.0 && receiver_mark_dist < REASONABLE_MARK )
    {
        return "receiver_marked";
    }
    if ( std::strcmp( simple.reject_reason, "target_congested" ) == 0
         && simple.nearest_opp_to_target_unum > 0 )
    {
        const rcsc::AbstractPlayerObject * opp
            = wm.theirPlayer( simple.nearest_opp_to_target_unum );
        if ( opp && opp->goalie() )
        {
            return "goalie_blocks_lane";
        }
        return "target_marked";
    }
    if ( std::strcmp( simple.reject_reason, "angle_invalid" ) == 0
         && simple.blocker_opponent_unum_cone > 0 )
    {
        return "defender_in_passing_lane";
    }
    if ( std::strcmp( simple.reject_reason, "opponent_intercepts_before_receiver" ) == 0
         && simple.blocker_opponent_unum_intercept > 0 )
    {
        return "defender_in_passing_lane";
    }
    if ( std::strcmp( simple.reject_reason, "angle_invalid" ) == 0
         && simple.blocker_opponent_unum_cone == 0 )
    {
        return "angle_too_narrow_without_blocker";
    }
    if ( simple.opponent_count_within_5m_target > 1
         || simple.opponent_count_near_path > 2 )
    {
        return "multiple_blockers";
    }
    if ( simple.blocker_opponent_unum_cone > 0
         || simple.blocker_opponent_unum_intercept > 0
         || strict.blocking_opponent_unum > 0 )
    {
        return "single_blocker_clear";
    }
    return "unknown";
}

void
writeSimpleBlockerFields( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                          const SimplePassCheckDiag & simple )
{
    writer.Key( "blocker_opponent_unum_cone" );
    writer.Int( simple.blocker_opponent_unum_cone );
    if ( simple.blocker_opponent_pos_cone.isValid() )
    {
        writeVec2( writer, "blocker_opponent_pos_cone", simple.blocker_opponent_pos_cone );
    }
    writer.Key( "blocker_distance_to_pass_segment" );
    writer.Double( simple.blocker_distance_to_pass_segment );
    writer.Key( "blocker_projection_on_segment" );
    writer.Double( simple.blocker_projection_on_segment );
    writer.Key( "cone_angle_to_receiver_deg" );
    writer.Double( simple.cone_angle_to_receiver_deg );
    writer.Key( "cone_threshold_angle_deg" );
    writer.Double( simple.eval_threshold_deg );
    writer.Key( "cone_angle_margin_deg" );
    writer.Double( simple.cone_angle_margin_deg );
    writer.Key( "blocker_opponent_unum_intercept" );
    writer.Int( simple.blocker_opponent_unum_intercept );
    if ( simple.blocker_opponent_pos_intercept.isValid() )
    {
        writeVec2( writer, "blocker_opponent_pos_intercept", simple.blocker_opponent_pos_intercept );
    }
    writer.Key( "nearest_opponent_to_target_unum" );
    writer.Int( simple.nearest_opp_to_target_unum );
    writer.Key( "nearest_opponent_to_target_dist" );
    writer.Double( simple.nearest_opp_to_target );
    writer.Key( "opponent_count_within_3m_target" );
    writer.Int( simple.opponent_count_within_3m_target );
    writer.Key( "opponent_count_within_5m_target" );
    writer.Int( simple.opponent_count_within_5m_target );
}

void
writeStrictBlockerFields( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                          const StrictCheckPassGenerator::DryRunResult & strict )
{
    writer.Key( "strict_blocker_unum" );
    writer.Int( strict.blocking_opponent_unum );
    if ( strict.blocking_opponent_pos.isValid() )
    {
        writeVec2( writer, "strict_blocker_pos", strict.blocking_opponent_pos );
    }
    writer.Key( "opponent_step" );
    writer.Int( strict.opponent_step );
    writer.Key( "receiver_step" );
    writer.Int( strict.receiver_step );
    writer.Key( "ball_travel_step" );
    writer.Int( strict.step );
    writer.Key( "safety_margin" );
    writer.Int( strict.safety_margin );
    writer.Key( "opponent_reach_margin" );
    writer.Int( strict.opponent_reach_margin );
    writer.Key( "opponent_distance_to_target" );
    writer.Double( strict.opponent_distance_to_target );
    writer.Key( "opponent_distance_to_path" );
    writer.Double( strict.opponent_distance_to_path );
}

bool
isSafeProxy( const SimplePassCheckDiag & simple,
             const StrictCheckPassGenerator::DryRunResult & strict,
             const double receiver_mark_dist,
             const double nearest_path,
             const double danger )
{
    return ( simple.pass_check_ok
             && strict.strict_accepted
             && strict.safe_with_noise
             && ( receiver_mark_dist < 0.0 || receiver_mark_dist >= MARK_DIST_OK )
             && nearest_path >= 3.0
             && danger <= 0.0 );
}

void
writeRepositionRow( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                    const rcsc::WorldModel & wm,
                    const PredictState & base_state,
                    const rcsc::AbstractPlayerObject & holder,
                    const rcsc::AbstractPlayerObject & receiver,
                    const rcsc::Vector2D & alt_target,
                    const char * move_kind,
                    const rcsc::Vector2D & hyp_receiver_pos )
{
    const double pass_distance = holder.pos().dist( alt_target );
    const double ball_speed = ballSpeedForPass( pass_distance );

    SimplePassCheckDiag simple;
    simplePassCheckerDiagnose( base_state,
                               holder,
                               receiver,
                               alt_target,
                               ball_speed,
                               simple,
                               &hyp_receiver_pos );

    StrictCheckPassGenerator::DryRunResult strict;
    StrictCheckPassGenerator::instance().dryRunReceivePoint( wm,
                                                             receiver.unum(),
                                                             alt_target,
                                                             strict,
                                                             &hyp_receiver_pos );

    const double danger = gameAnalysisDangerEvalForTarget( wm, alt_target );
    const double nearest_path
        = gameAnalysisNearestOpponentDistToSegment( wm, holder.pos(), alt_target );
    GameAnalysisKickDecisionRecord recv_mark;
    gameAnalysisFillPassReceiver( wm, receiver.unum(), hyp_receiver_pos, recv_mark );

    const rcsc::ServerParam & sp = rcsc::ServerParam::i();
    const bool field_valid
        = ( hyp_receiver_pos.isValid()
            && hyp_receiver_pos.absX() <= sp.pitchHalfLength()
            && hyp_receiver_pos.absY() <= sp.pitchHalfWidth() );
    const bool offside = ( hyp_receiver_pos.x > wm.offsideLineX() + 0.5 );

    writer.StartObject();
    writer.Key( "move_kind" ); writer.String( move_kind );
    writeVec2( writer, "hyp_receiver_pos", hyp_receiver_pos );
    writer.Key( "field_valid" ); writer.Bool( field_valid );
    writer.Key( "offside" ); writer.Bool( offside );
    writer.Key( "target_lane" );
    writer.String( gameAnalysisAttackLaneFromPos( alt_target ) );
    writer.Key( "target_dist_to_goal" );
    writer.Double( gameAnalysisDistToGoal( wm, alt_target ) );
    writer.Key( "target_abs_y" ); writer.Double( std::fabs( alt_target.y ) );
    writer.Key( "pass_check_ok" ); writer.Bool( simple.pass_check_ok );
    writer.Key( "strict_accepted" ); writer.Bool( strict.strict_accepted );
    writer.Key( "safe_with_noise_proxy" );
    writer.Bool( isSafeProxy( simple,
                              strict,
                              recv_mark.receiver_nearest_opp_dist,
                              nearest_path,
                              danger ) );
    writer.Key( "danger_eval_proxy" ); writer.Double( danger );
    writer.Key( "nearest_opponent_to_target" );
    writer.Double( simple.nearest_opp_to_target );
    writer.Key( "nearest_opponent_to_path" ); writer.Double( nearest_path );
    writer.Key( "receiver_reach_step" ); writer.Int( strict.receiver_step );
    writer.Key( "opponent_step" ); writer.Int( strict.opponent_step );
    writer.Key( "safety_margin" ); writer.Int( strict.safety_margin );
    writer.EndObject();
}

const char *
classifyCycleReposition( const std::vector< std::pair< const char *, bool > > & opens,
                         const bool current_blocked,
                         const int dominant_blocker_unum )
{
    bool center_open = false;
    bool back_open = false;
    bool forward_open = false;
    bool diag_open = false;
    bool any_open = false;

    for ( std::vector< std::pair< const char *, bool > >::const_iterator it = opens.begin();
          it != opens.end();
          ++it )
    {
        if ( ! it->second )
        {
            continue;
        }
        any_open = true;
        if ( std::strstr( it->first, "center" ) && ! std::strstr( it->first, "forward" )
             && ! std::strstr( it->first, "back" ) )
        {
            center_open = true;
        }
        if ( std::strstr( it->first, "back_center" ) )
        {
            back_open = true;
        }
        if ( std::strstr( it->first, "forward" ) )
        {
            forward_open = true;
        }
        if ( std::strstr( it->first, "diag" ) )
        {
            diag_open = true;
        }
    }

    if ( ! any_open )
    {
        if ( current_blocked && dominant_blocker_unum > 0 )
        {
            return "blocked_by_same_opponent_all_variants";
        }
        if ( current_blocked )
        {
            return "pass_lane_physical_block";
        }
        return "no_small_move_opens_lane";
    }
    if ( center_open && ! forward_open )
    {
        return "small_center_move_opens_lane";
    }
    if ( back_open )
    {
        return "backward_center_pocket_opens_lane";
    }
    if ( forward_open && ! center_open )
    {
        return "forward_run_still_blocked";
    }
    if ( diag_open )
    {
        return "small_center_move_opens_lane";
    }
    if ( current_blocked )
    {
        return "support_positioning_problem";
    }
    return "receiver_current_position_blocked";
}

} // namespace

void
gameAnalysisLogWingSupportPassLaneBlockerAudit( const rcsc::WorldModel & wm,
                                                const ActionChainGraph & graph )
{
    if ( ! eligibleCarrier( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }

    StrictCheckPassGenerator::instance().generate( wm );

    const PredictState base_state( wm );
    const rcsc::AbstractPlayerObject & holder = wm.self();
    const rcsc::Vector2D carrier_pos = holder.pos();

    bool any_row = false;
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "wing_support_pass_lane_blocker_audit" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "carrier_unum" ); writer.Int( holder.unum() );
    writeVec2( writer, "carrier_pos", carrier_pos );
    writer.Key( "targets" );
    writer.StartArray();

    for ( int recv_unum = 10; recv_unum <= 11; ++recv_unum )
    {
        const rcsc::AbstractPlayerObject * receiver = wm.ourPlayer( recv_unum );
        if ( ! receiver || receiver->unum() != recv_unum || ! receiver->pos().isValid() )
        {
            continue;
        }

        GameAnalysisKickDecisionRecord recv_info;
        gameAnalysisFillPassReceiver( wm, recv_unum, receiver->pos(), recv_info );
        if ( recv_info.receiver_nearest_opp_dist >= 0.0
             && recv_info.receiver_nearest_opp_dist < REASONABLE_MARK )
        {
            continue;
        }

        double gen_base = -1.0e10;
        {
            PredictState recv_state( base_state, 2, recv_unum, receiver->pos() );
            SampleFieldEvaluatorComponents recv_ev;
            sampleFieldEvaluatorDecompose( recv_state, wm, recv_ev );
            gen_base = recv_ev.raw_total;
        }
        for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
                  = graph.firstStepCandidates().begin();
              it != graph.firstStepCandidates().end();
              ++it )
        {
            const CooperativeAction & action = it->pair.action();
            if ( action.category() != CooperativeAction::Pass
                 || action.targetPlayerUnum() != recv_unum )
            {
                continue;
            }
            PredictState post( base_state, 2, recv_unum, action.targetPoint() );
            SampleFieldEvaluatorComponents ev;
            sampleFieldEvaluatorDecompose( post, wm, ev );
            if ( ev.raw_total > gen_base )
            {
                gen_base = ev.raw_total;
            }
        }

        std::vector< std::pair< const char *, rcsc::Vector2D > > better_alts;
        buildBetterAltTargets( wm,
                               carrier_pos,
                               receiver->pos(),
                               base_state,
                               recv_unum,
                               gen_base,
                               better_alts );
        if ( better_alts.empty() )
        {
            continue;
        }

        std::vector< std::pair< const char *, rcsc::Vector2D > > reposition_specs;
        buildReceiverRepositionSpecs( receiver->pos(), reposition_specs );

        for ( std::vector< std::pair< const char *, rcsc::Vector2D > >::const_iterator
                  ait = better_alts.begin();
              ait != better_alts.end();
              ++ait )
        {
            const rcsc::Vector2D & target = ait->second;
            const double pass_distance = holder.pos().dist( target );
            const double ball_speed = ballSpeedForPass( pass_distance );

            SimplePassCheckDiag simple;
            simplePassCheckerDiagnose( base_state,
                                       holder,
                                       *receiver,
                                       target,
                                       ball_speed,
                                       simple );

            StrictCheckPassGenerator::DryRunResult strict;
            StrictCheckPassGenerator::instance().dryRunReceivePoint( wm,
                                                                     recv_unum,
                                                                     target,
                                                                     strict );

            if ( simple.pass_check_ok && strict.strict_accepted && strict.safe_with_noise )
            {
                continue;
            }

            any_row = true;
            writer.StartObject();
            writer.Key( "receiver_unum" ); writer.Int( recv_unum );
            writer.Key( "alt_kind" ); writer.String( ait->first );
            writeVec2( writer, "target", target );
            writer.Key( "target_lane" );
            writer.String( gameAnalysisAttackLaneFromPos( target ) );
            writer.Key( "target_dist_to_goal" );
            writer.Double( gameAnalysisDistToGoal( wm, target ) );
            writer.Key( "target_abs_y" ); writer.Double( std::fabs( target.y ) );
            writer.Key( "rejection_reason" );
            writer.String( simple.pass_check_ok ? strict.strict_reject_reason
                                                : simple.reject_reason );
            writer.Key( "simple_pass_reason" ); writer.String( simple.reject_reason );
            writer.Key( "strict_reason" ); writer.String( strict.strict_reject_reason );
            writer.Key( "pass_check_ok" ); writer.Bool( simple.pass_check_ok );
            writer.Key( "strict_accepted" ); writer.Bool( strict.strict_accepted );

            writeSimpleBlockerFields( writer, simple );
            writeStrictBlockerFields( writer, strict );

            writer.Key( "blockage_classification" );
            writer.String( classifyBlockage( wm, simple, strict, recv_info.receiver_nearest_opp_dist ) );

            const int dominant_blocker
                = ( simple.blocker_opponent_unum_cone > 0
                    ? simple.blocker_opponent_unum_cone
                    : ( simple.blocker_opponent_unum_intercept > 0
                        ? simple.blocker_opponent_unum_intercept
                        : strict.blocking_opponent_unum ) );

            std::vector< std::pair< const char *, bool > > open_flags;
            writer.Key( "receiver_reposition_tests" );
            writer.StartArray();
            for ( std::vector< std::pair< const char *, rcsc::Vector2D > >::const_iterator
                      rit = reposition_specs.begin();
                  rit != reposition_specs.end();
                  ++rit )
            {
                writeRepositionRow( writer,
                                    wm,
                                    base_state,
                                    holder,
                                    *receiver,
                                    target,
                                    rit->first,
                                    rit->second );

                SimplePassCheckDiag hyp_simple;
                simplePassCheckerDiagnose( base_state,
                                           holder,
                                           *receiver,
                                           target,
                                           ball_speed,
                                           hyp_simple,
                                           &rit->second );
                StrictCheckPassGenerator::DryRunResult hyp_strict;
                StrictCheckPassGenerator::instance().dryRunReceivePoint(
                    wm,
                    recv_unum,
                    target,
                    hyp_strict,
                    &rit->second );
                const double danger = gameAnalysisDangerEvalForTarget( wm, target );
                const double nearest_path
                    = gameAnalysisNearestOpponentDistToSegment( wm,
                                                                holder.pos(),
                                                                target );
                GameAnalysisKickDecisionRecord hyp_mark;
                gameAnalysisFillPassReceiver( wm, recv_unum, rit->second, hyp_mark );
                const bool opens = isSafeProxy( hyp_simple,
                                                hyp_strict,
                                                hyp_mark.receiver_nearest_opp_dist,
                                                nearest_path,
                                                danger );
                open_flags.push_back( std::make_pair( rit->first, opens ) );
            }
            writer.EndArray();

            const bool current_blocked = ! isSafeProxy(
                simple,
                strict,
                recv_info.receiver_nearest_opp_dist,
                gameAnalysisNearestOpponentDistToSegment( wm, holder.pos(), target ),
                gameAnalysisDangerEvalForTarget( wm, target ) );

            writer.Key( "reposition_classification" );
            writer.String( classifyCycleReposition( open_flags,
                                                    current_blocked,
                                                    dominant_blocker ) );
            writer.Key( "dominant_blocker_unum" );
            writer.Int( dominant_blocker );

            writer.EndObject();
        }
    }

    writer.EndArray();
    if ( ! any_row )
    {
        return;
    }

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
