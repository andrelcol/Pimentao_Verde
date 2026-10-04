#include "game_analysis_logger.h"

#include "game_analysis_progression_log.h"
#include "game_analysis_context.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>
#include <rapidjson/document.h>

#include <fstream>

#include <rcsc/common/server_param.h>
#include <rcsc/geom/vector_2d.h>
#include <rcsc/game_mode.h>
#include <rcsc/player/world_model.h>
#include <rcsc/player/player_object.h>

#include <algorithm>
#include <cstdio>
#include <ctime>
#include <cstring>
#include <vector>
#include <sys/stat.h>
#include <sys/types.h>
#include <dirent.h>

namespace {

const int META_OPPONENT_WAIT_MAX_CYCLE = 100;
const int SUPPORT_POSSESSION_INTERVAL = 10;
const double SUPPORT_POSSESSION_NEAR_BALL_MAX_DIST = 2.5;
const double SUPPORT_FORWARD_PASS_MAX_DIST = 25.0;
const double SUPPORT_SAFE_FORWARD_OPP_DIST = 3.5;
const double SUPPORT_SAFE_BACKWARD_OPP_DIST = 3.0;

std::string
sanitizeName( const std::string & name )
{
    if ( name.empty() )
    {
        return "unknown";
    }

    std::string out;
    out.reserve( name.size() );
    for ( std::size_t i = 0; i < name.size(); ++i )
    {
        const char c = name[i];
        if ( ( c >= 'a' && c <= 'z' )
             || ( c >= 'A' && c <= 'Z' )
             || ( c >= '0' && c <= '9' )
             || c == '-' || c == '_' )
        {
            out += c;
        }
        else
        {
            out += '_';
        }
    }
    return out;
}

bool
mkdirOne( const std::string & path )
{
    if ( path.empty() )
    {
        return false;
    }

    struct stat st;
    if ( stat( path.c_str(), &st ) == 0 )
    {
        return S_ISDIR( st.st_mode );
    }

    return ::mkdir( path.c_str(), 0755 ) == 0;
}

bool
mkdirRecursive( const std::string & path )
{
    if ( path.empty() )
    {
        return false;
    }

    if ( mkdirOne( path ) )
    {
        return true;
    }

    const std::size_t slash = path.find_last_of( '/' );
    if ( slash == std::string::npos || slash == 0 )
    {
        return false;
    }

    const std::string parent = path.substr( 0, slash );
    if ( ! mkdirRecursive( parent ) )
    {
        return false;
    }

    return mkdirOne( path );
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" );
    writer.Double( v.x );
    writer.Key( "y" );
    writer.Double( v.y );
    writer.EndObject();
}

void
writeSelfPos( rapidjson::Writer< rapidjson::StringBuffer > & writer,
              const rcsc::Vector2D & pos )
{
    if ( gameAnalysisPositionValid( pos ) )
    {
        writeVec2( writer, "self_pos", pos );
        return;
    }

    writer.Key( "self_pos_valid" );
    writer.Bool( false );
}

std::string
formatIsoLocal( const std::time_t t )
{
    std::tm tm_buf;
#if defined( _WIN32 )
    localtime_s( &tm_buf, &t );
#else
    localtime_r( &t, &tm_buf );
#endif

    char iso_buf[32];
    std::strftime( iso_buf, sizeof( iso_buf ), "%Y-%m-%dT%H:%M:%S", &tm_buf );
    return std::string( iso_buf );
}

double
nearestOpponentToPoint( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & point )
{
    double best = -1.0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 || ! opp->pos().isValid() )
        {
            continue;
        }
        const double d = opp->pos().dist( point );
        if ( best < 0.0 || d < best )
        {
            best = d;
        }
    }
    return best;
}

bool
isCentralOrHalfSpaceLane( const char * lane )
{
    return lane
        && ( std::strcmp( lane, "center" ) == 0
             || std::strcmp( lane, "half_space" ) == 0 );
}

double
medianOf( std::vector< double > values )
{
    if ( values.empty() )
    {
        return -1.0;
    }
    std::sort( values.begin(), values.end() );
    const std::size_t mid = values.size() / 2;
    if ( values.size() % 2 == 1 )
    {
        return values[mid];
    }
    return ( values[mid - 1] + values[mid] ) * 0.5;
}

double
averageOf( const std::vector< double > & values )
{
    if ( values.empty() )
    {
        return -1.0;
    }
    double total = 0.0;
    for ( std::vector< double >::const_iterator it = values.begin();
          it != values.end();
          ++it )
    {
        total += *it;
    }
    return total / static_cast< double >( values.size() );
}

struct PossessionCarrier {
    bool valid = false;
    bool kickable_by_us = false;
    int unum = 0;
    rcsc::Vector2D pos = rcsc::Vector2D::INVALIDATED;
    double dist_to_ball = 1000.0;
    const char * reason = "";
};

PossessionCarrier
detectPossessionCarrier( const rcsc::WorldModel & wm )
{
    PossessionCarrier carrier;
    const rcsc::Vector2D ball_pos = wm.ball().pos();

    if ( wm.self().isKickable() )
    {
        carrier.valid = true;
        carrier.kickable_by_us = true;
        carrier.unum = wm.self().unum();
        carrier.pos = wm.self().pos();
        carrier.dist_to_ball = ball_pos.dist( carrier.pos );
        carrier.reason = "self_kickable";
        return carrier;
    }

    if ( wm.kickableTeammate() )
    {
        const rcsc::PlayerObject * tm = wm.kickableTeammate();
        carrier.valid = true;
        carrier.kickable_by_us = true;
        carrier.unum = tm->unum();
        carrier.pos = tm->pos();
        carrier.dist_to_ball = ball_pos.dist( carrier.pos );
        carrier.reason = "teammate_kickable";
        return carrier;
    }

    const rcsc::PlayerObject::Cont & tms = wm.teammatesFromBall();
    if ( tms.empty() || ! tms.front() || ! tms.front()->pos().isValid() )
    {
        return carrier;
    }

    const double tm_dist = tms.front()->distFromBall();
    double opp_dist = 1000.0;
    if ( ! wm.opponentsFromBall().empty() && wm.opponentsFromBall().front() )
    {
        opp_dist = wm.opponentsFromBall().front()->distFromBall();
    }

    if ( tm_dist <= SUPPORT_POSSESSION_NEAR_BALL_MAX_DIST
         && tm_dist + 0.3 < opp_dist )
    {
        carrier.valid = true;
        carrier.kickable_by_us = false;
        carrier.unum = tms.front()->unum();
        carrier.pos = tms.front()->pos();
        carrier.dist_to_ball = tm_dist;
        carrier.reason = "nearest_teammate_controls_ball";
    }
    return carrier;
}

void
appendMatchSettingsFields( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                           const Setting * setting,
                           const GameAnalysisSetting * ga )
{
    const ChainActionSetting * chain = setting->mChainAction;
    const OffensiveMoveSetting * offensive = setting->mOffensiveMove;

    writer.Key( "use_smart_shoot" );
    writer.Bool( chain->mUseSmartShoot );
    writer.Key( "use_shoot_safe" );
    writer.Bool( chain->mUseShootSafe );
    writer.Key( "chain_depth" );
    writer.Int( chain->mChainDeph );
    writer.Key( "chain_node_number" );
    writer.Int( chain->mChainNodeNumber );
    writer.Key( "use_one_vs_one_feint" );
    writer.Bool( chain->mUseOneVsOneFeint );
    writer.Key( "use_centralizing_final_third_dribble" );
    writer.Bool( chain->mUseCentralizingFinalThirdDribble );
    writer.Key( "use_centralizing_chain_dribble" );
    writer.Bool( chain->mUseCentralizingChainDribble );
    writer.Key( "centralizing_chain_dribble_y_factor" );
    writer.Double( chain->mCentralizingChainDribbleYFactor );
    writer.Key( "centralizing_chain_dribble_max_abs_y" );
    writer.Double( chain->mCentralizingChainDribbleMaxAbsY );
    writer.Key( "centralizing_chain_dribble_min_self_abs_y" );
    writer.Double( chain->mCentralizingChainDribbleMinSelfAbsY );
    writer.Key( "centralizing_chain_dribble_min_self_x" );
    writer.Double( chain->mCentralizingChainDribbleMinSelfX );
    writer.Key( "centralizing_chain_dribble_min_target_x" );
    writer.Double( chain->mCentralizingChainDribbleMinTargetX );
    writer.Key( "centralizing_chain_dribble_use_approach_zone" );
    writer.Bool( chain->mCentralizingChainDribbleUseApproachZone );
    writer.Key( "use_central_lane_raw_best_tiebreak" );
    writer.Bool( chain->mUseCentralLaneRawBestTieBreak );
    writer.Key( "central_lane_raw_best_score_margin" );
    writer.Double( chain->mCentralLaneRawBestScoreMargin );
    writer.Key( "central_lane_raw_best_max_abs_y" );
    writer.Double( chain->mCentralLaneRawBestMaxAbsY );
    writer.Key( "central_lane_raw_best_allow_half_space" );
    writer.Bool( chain->mCentralLaneRawBestAllowHalfSpace );
    writer.Key( "central_lane_raw_best_apply_to_pass" );
    writer.Bool( chain->mCentralLaneRawBestApplyToPass );
    writer.Key( "central_lane_raw_best_apply_to_dribble" );
    writer.Bool( chain->mCentralLaneRawBestApplyToDribble );
    writer.Key( "use_centrality_reward_evaluator" );
    writer.Bool( chain->mUseCentralityRewardEvaluator );
    writer.Key( "centrality_reward_max_bonus" );
    writer.Double( chain->mCentralityRewardMaxBonus );
    writer.Key( "centrality_reward_start_x" );
    writer.Double( chain->mCentralityRewardStartX );
    writer.Key( "centrality_reward_max_abs_y" );
    writer.Double( chain->mCentralityRewardMaxAbsY );
    writer.Key( "centrality_reward_target_abs_y" );
    writer.Double( chain->mCentralityRewardTargetAbsY );
    writer.Key( "centrality_reward_apply_to_pass" );
    writer.Bool( chain->mCentralityRewardApplyToPass );
    writer.Key( "centrality_reward_apply_to_dribble" );
    writer.Bool( chain->mCentralityRewardApplyToDribble );
    writer.Key( "use_approach_central_lane_reward" );
    writer.Bool( chain->mUseApproachCentralLaneReward );
    writer.Key( "approach_central_lane_reward_bonus" );
    writer.Double( chain->mApproachCentralLaneRewardBonus );
    writer.Key( "approach_central_lane_reward_min_self_x" );
    writer.Double( chain->mApproachCentralLaneRewardMinSelfX );
    writer.Key( "approach_central_lane_reward_min_target_x" );
    writer.Double( chain->mApproachCentralLaneRewardMinTargetX );
    writer.Key( "approach_central_lane_reward_apply_to_pass" );
    writer.Bool( chain->mApproachCentralLaneRewardApplyToPass );
    writer.Key( "approach_central_lane_reward_apply_to_dribble" );
    writer.Bool( chain->mApproachCentralLaneRewardApplyToDribble );
    writer.Key( "approach_central_lane_reward_allow_center" );
    writer.Bool( chain->mApproachCentralLaneRewardAllowCenter );
    writer.Key( "approach_central_lane_reward_allow_half_space" );
    writer.Bool( chain->mApproachCentralLaneRewardAllowHalfSpace );
    writer.Key( "use_line_break_pass_preference" );
    writer.Bool( chain->mUseLineBreakPassPreference );
    writer.Key( "line_break_pass_preference_score_margin" );
    writer.Double( chain->mLineBreakPassPreferenceScoreMargin );
    writer.Key( "line_break_pass_preference_min_carrier_x" );
    writer.Double( chain->mLineBreakPassPreferenceMinCarrierX );
    writer.Key( "line_break_pass_preference_min_target_x_gain" );
    writer.Double( chain->mLineBreakPassPreferenceMinTargetXGain );
    writer.Key( "line_break_pass_preference_max_receiver_mark_dist" );
    writer.Double( chain->mLineBreakPassPreferenceMaxReceiverMarkDist );
    writer.Key( "line_break_pass_preference_dry_run" );
    writer.Bool( chain->mLineBreakPassPreferenceDryRun );
    writer.Key( "use_progressive_pass_tier_bonus" );
    writer.Bool( chain->mUseProgressivePassTierBonus );
    writer.Key( "progressive_pass_tier2_bonus" );
    writer.Double( chain->mProgressivePassTier2Bonus );
    writer.Key( "progressive_pass_tier3_bonus" );
    writer.Double( chain->mProgressivePassTier3Bonus );
    writer.Key( "progressive_pass_tier4_bonus" );
    writer.Double( chain->mProgressivePassTier4Bonus );
    writer.Key( "progressive_pass_bonus_apply_only_when_selected_tier_low" );
    writer.Bool( chain->mProgressivePassBonusApplyOnlyWhenSelectedTierLow );
    writer.Key( "progressive_pass_bonus_min_intercept_margin" );
    writer.Double( chain->mProgressivePassBonusMinInterceptMargin );
    writer.Key( "progressive_pass_bonus_max_score_gap" );
    writer.Double( chain->mProgressivePassBonusMaxScoreGap );
    writer.Key( "progressive_pass_bonus_allow_medium_risk" );
    writer.Bool( chain->mProgressivePassBonusAllowMediumRisk );
    writer.Key( "progressive_pass_bonus_allow_high_risk" );
    writer.Bool( chain->mProgressivePassBonusAllowHighRisk );
    writer.Key( "use_advanced_offensive_support" );
    writer.Bool( offensive ? offensive->mUseAdvancedOffensiveSupport : false );
    writer.Key( "advanced_support_carrier_min_x" );
    writer.Double( offensive ? offensive->mAdvancedSupportCarrierMinX : 20.0 );
    writer.Key( "advanced_support_min_forward_options" );
    writer.Int( offensive ? offensive->mAdvancedSupportMinForwardOptions : 2 );
    writer.Key( "advanced_support_max_central_ahead" );
    writer.Int( offensive ? offensive->mAdvancedSupportMaxCentralAhead : 1 );
    writer.Key( "advanced_support_target_x_offset" );
    writer.Double( offensive ? offensive->mAdvancedSupportTargetXOffset : 8.0 );
    writer.Key( "advanced_support_max_target_x" );
    writer.Double( offensive ? offensive->mAdvancedSupportMaxTargetX : 42.0 );
    writer.Key( "advanced_support_half_space_y" );
    writer.Double( offensive ? offensive->mAdvancedSupportHalfSpaceY : 12.0 );
    writer.Key( "advanced_support_center_y" );
    writer.Double( offensive ? offensive->mAdvancedSupportCenterY : 0.0 );
    writer.Key( "use_advanced_offensive_support_v2" );
    writer.Bool( offensive ? offensive->mUseAdvancedOffensiveSupportV2 : false );
    writer.Key( "advanced_support_v2_carrier_min_x" );
    writer.Double( offensive ? offensive->mAdvancedSupportV2CarrierMinX : 20.0 );
    writer.Key( "advanced_support_v2_small_forward_margin" );
    writer.Double( offensive ? offensive->mAdvancedSupportV2SmallForwardMargin : 2.0 );
    writer.Key( "advanced_support_v2_forward_offset" );
    writer.Double( offensive ? offensive->mAdvancedSupportV2ForwardOffset : 7.0 );
    writer.Key( "advanced_support_v2_max_safe_x" );
    writer.Double( offensive ? offensive->mAdvancedSupportV2MaxSafeX : 42.0 );
    writer.Key( "advanced_support_v2_half_space_y" );
    writer.Double( offensive ? offensive->mAdvancedSupportV2HalfSpaceY : 12.0 );
    writer.Key( "advanced_support_v2_center_y" );
    writer.Double( offensive ? offensive->mAdvancedSupportV2CenterY : 0.0 );
    writer.Key( "advanced_support_v2_min_safe_forward_options" );
    writer.Int( offensive ? offensive->mAdvancedSupportV2MinSafeForwardOptions : 2 );
    writer.Key( "advanced_support_v2_max_central_ahead_options" );
    writer.Int( offensive ? offensive->mAdvancedSupportV2MaxCentralAheadOptions : 1 );
    writer.Key( "advanced_support_v2_min_opponent_dist_to_slot" );
    writer.Double( offensive ? offensive->mAdvancedSupportV2MinOpponentDistToSlot : 3.0 );
    writer.Key( "advanced_support_v2_hold_cycles" );
    writer.Int( offensive ? offensive->mAdvancedSupportV2HoldCycles : 6 );
    writer.Key( "advanced_support_v2_max_assignment_distance" );
    writer.Double( offensive ? offensive->mAdvancedSupportV2MaxAssignmentDistance : 15.0 );
    writer.Key( "advanced_support_v2_release_if_kickable" );
    writer.Bool( offensive ? offensive->mAdvancedSupportV2ReleaseIfKickable : true );
    writer.Key( "advanced_support_v2_release_if_unsafe" );
    writer.Bool( offensive ? offensive->mAdvancedSupportV2ReleaseIfUnsafe : true );
    writer.Key( "advanced_support_v2_release_if_offside_risk" );
    writer.Bool( offensive ? offensive->mAdvancedSupportV2ReleaseIfOffsideRisk : true );
    writer.Key( "advanced_support_v2_use_third_runner" );
    writer.Bool( offensive ? offensive->mAdvancedSupportV2UseThirdRunner : false );
    writer.Key( "use_advanced_offensive_support_v22" );
    writer.Bool( offensive ? offensive->mUseAdvancedOffensiveSupportV22 : false );
    writer.Key( "advanced_support_v22_carrier_min_x" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22CarrierMinX : 18.0 );
    writer.Key( "advanced_support_v22_hold_cycles" );
    writer.Int( offensive ? offensive->mAdvancedSupportV22HoldCycles : 8 );
    writer.Key( "advanced_support_v22_max_assignment_distance" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22MaxAssignmentDistance : 8.0 );
    writer.Key( "advanced_support_v22_forward_offset" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22ForwardOffset : 5.0 );
    writer.Key( "advanced_support_v22_small_forward_margin" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22SmallForwardMargin : 1.5 );
    writer.Key( "advanced_support_v22_half_space_y" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22HalfSpaceY : 12.0 );
    writer.Key( "advanced_support_v22_center_y" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22CenterY : 0.0 );
    writer.Key( "advanced_support_v22_max_safe_x" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22MaxSafeX : 42.0 );
    writer.Key( "advanced_support_v22_min_opponent_dist_to_slot" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22MinOpponentDistToSlot : 3.0 );
    writer.Key( "advanced_support_v22_use_third_runner" );
    writer.Bool( offensive ? offensive->mAdvancedSupportV22UseThirdRunner : false );
    writer.Key( "advanced_support_v22_enable_reachable_pocket" );
    writer.Bool( offensive ? offensive->mAdvancedSupportV22EnableReachablePocket : true );
    writer.Key( "advanced_support_v22_max_runner_carrier_distance" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22MaxRunnerCarrierDistance : 18.0 );
    writer.Key( "advanced_support_v22_pocket_max_assignment_distance" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22PocketMaxAssignmentDistance : 8.0 );
    writer.Key( "advanced_support_v22_pocket_forward_step" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22PocketForwardStep : 2.0 );
    writer.Key( "advanced_support_v22_pocket_center_blend" );
    writer.Double( offensive ? offensive->mAdvancedSupportV22PocketCenterBlend : 0.5 );
    writer.Key( "advanced_support_v22_log_rejected_ideal_only_when_pocket_candidate" );
    writer.Bool( offensive ? offensive->mAdvancedSupportV22LogRejectedIdealOnlyWhenPocketCandidate : true );
    writer.Key( "use_advanced_offensive_support_v221_pocket_search" );
    writer.Bool( offensive ? offensive->mUseAdvancedOffensiveSupportV221PocketSearch : false );
    writer.Key( "advanced_support_v221_pocket_search_max_candidates" );
    writer.Int( offensive ? offensive->mAdvancedSupportV221PocketSearchMaxCandidates : 15 );
    writer.Key( "advanced_support_v221_pocket_search_angles_deg" );
    writer.StartArray();
    writer.Double( 0.0 );
    writer.Double( 15.0 );
    writer.Double( -15.0 );
    writer.Double( 30.0 );
    writer.Double( -30.0 );
    writer.EndArray();
    writer.Key( "advanced_support_v221_pocket_search_radials" );
    writer.StartArray();
    writer.Double( 1.0 );
    writer.Double( 0.85 );
    writer.Double( 0.70 );
    writer.EndArray();
    writer.Key( "advanced_support_v221_pocket_search_sort" );
    writer.String( "min_dist_to_ideal,min_runner_displacement,generation_index" );
    writer.Key( "advanced_support_v221_version" );
    writer.String( "v2_2_1_reachable_pocket_search" );
    writer.Key( "use_advanced_offensive_support_v222_region_pocket" );
    writer.Bool( offensive ? offensive->mUseAdvancedOffensiveSupportV222RegionPocket : false );
    writer.Key( "advanced_support_v222_region_pocket_max_candidates" );
    writer.Int( offensive ? offensive->mAdvancedSupportV222RegionPocketMaxCandidates : 15 );
    writer.Key( "advanced_support_v222_region_pocket_angles_deg" );
    writer.StartArray();
    writer.Double( 0.0 );
    writer.Double( 15.0 );
    writer.Double( -15.0 );
    writer.Double( 30.0 );
    writer.Double( -30.0 );
    writer.EndArray();
    writer.Key( "advanced_support_v222_region_pocket_radials" );
    writer.StartArray();
    writer.Double( 0.95 );
    writer.Double( 0.80 );
    writer.Double( 0.65 );
    writer.EndArray();
    writer.Key( "advanced_support_v222_region_pocket_sort" );
    writer.String( "first_valid_in_generation_order" );
    writer.Key( "advanced_support_v222_version" );
    writer.String( "v2_2_2_region_aware_pocket" );
    writer.Key( "log_advanced_support_v222_worldmodel_shadow" );
    writer.Bool( ga ? ga->mLogAdvancedSupportV222WorldModelShadow : false );
    writer.Key( "use_p9_half_space_support" );
    writer.Bool( offensive ? offensive->mUseP9HalfSpaceSupport : false );
    writer.Key( "p9_half_space_support_enable_u10" );
    writer.Bool( offensive ? offensive->mP9HalfSpaceSupportEnableU10 : true );
    writer.Key( "p9_half_space_support_enable_u11" );
    writer.Bool( offensive ? offensive->mP9HalfSpaceSupportEnableU11 : true );
    writer.Key( "p9_half_space_support_hold_cycles" );
    writer.Int( offensive ? offensive->mP9HalfSpaceSupportHoldCycles : 5 );
    writer.Key( "use_p9_presupport_u10" );
    writer.Bool( offensive ? offensive->mUseP9HalfSpaceSupportPreSupportU10 : false );
    writer.Key( "p9_presupport_trigger_ball_wing_progression" );
    writer.Bool( offensive ? offensive->mP9HalfSpaceSupportTriggerBallWingProgression : false );
    writer.Key( "p9_presupport_extend_on_p9_carrier" );
    writer.Bool( offensive ? offensive->mP9HalfSpaceSupportExtendOnP9Carrier : false );
    writer.Key( "p9_presupport_extend_cycles_after_p9_carrier" );
    writer.Int( offensive ? offensive->mP9HalfSpaceSupportExtendCyclesAfterP9Carrier : 3 );
    writer.Key( "p9_presupport_relax_p9_left_wing_before_carrier" );
    writer.Bool( offensive ? offensive->mP9HalfSpaceSupportRelaxP9LeftWingReleaseBeforeCarrier : false );
    writer.Key( "p9_presupport_p9_left_wing_tolerance_cycles" );
    writer.Int( offensive ? offensive->mP9HalfSpaceSupportP9LeftWingReleaseToleranceCycles : 2 );
    writer.Key( "p9_presupport_relax_target_marked_during_handoff" );
    writer.Bool( offensive ? offensive->mP9HalfSpaceSupportRelaxTargetMarkedDuringHandoff : false );
    writer.Key( "p9_presupport_heavy_mark_dist" );
    writer.Double( offensive ? offensive->mP9HalfSpaceSupportHeavyMarkDist : 3.0 );
    writer.Key( "p9_presupport_u10_slot_dx" );
    writer.Double( offensive ? offensive->mP9HalfSpaceSupportU10SlotDx : 3.0 );
    writer.Key( "p9_presupport_u10_slot_inward" );
    writer.Double( offensive ? offensive->mP9HalfSpaceSupportU10SlotInward : 11.0 );
    writer.Key( "game_analysis_full_mode" );
    writer.Bool( ga ? ga->mGameAnalysisLogFullMode : false );
    writer.Key( "game_analysis_snapshot_interval" );
    writer.Int( ga ? ga->mGameAnalysisSnapshotInterval : 50 );
    writer.Key( "game_analysis_top_n_candidates" );
    writer.Int( ga ? ga->mGameAnalysisTopNCandidates : 5 );
}

void
appendServerParamFields( rapidjson::Writer< rapidjson::StringBuffer > & writer )
{
    const rcsc::ServerParam & SP = rcsc::ServerParam::i();

    writer.Key( "server_param" );
    writer.StartObject();
    writer.Key( "ball_decay" );
    writer.Double( SP.ballDecay() );
    writer.Key( "ball_speed_max" );
    writer.Double( SP.ballSpeedMax() );
    writer.Key( "kick_power_rate" );
    writer.Double( SP.kickPowerRate() );
    writer.Key( "player_speed_max" );
    writer.Double( SP.defaultPlayerSpeedMax() );
    writer.Key( "dash_power_rate" );
    writer.Double( SP.defaultDashPowerRate() );
    writer.EndObject();
}

}

/*-------------------------------------------------------------------*/

GameAnalysisLogger &
GameAnalysisLogger::i()
{
    static GameAnalysisLogger s_instance;
    return s_instance;
}

/*-------------------------------------------------------------------*/

GameAnalysisLogger::GameAnalysisLogger()
    : M_enabled( false ),
      M_match_ready( false ),
      M_meta_written( false ),
      M_opponent_update_written( false ),
      M_last_play_mode_type( -1 ),
      M_last_snapshot_cycle( -1000000 ),
      M_snapshot_interval( 50 ),
      M_match_start_unix( 0 )
{
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisLogger::enabled() const
{
    return M_enabled;
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisLogger::appendJsonLine( const char * filename,
                                    const char * json_line )
{
    if ( ! M_match_ready || M_match_dir.empty() )
    {
        return false;
    }

    const std::string path = M_match_dir + "/" + filename;
    FILE * fp = std::fopen( path.c_str(), "a" );
    if ( ! fp )
    {
        return false;
    }

    std::fputs( json_line, fp );
    std::fputc( '\n', fp );
    std::fclose( fp );
    return true;
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisLogger::tryAttachExistingMatchDir( const rcsc::WorldModel & wm )
{
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    if ( ! ga )
    {
        return false;
    }

    const std::string our_name = sanitizeName( wm.ourTeamName() );
    const std::string side_suffix = std::string( "_" )
        + ( wm.ourSide() == rcsc::LEFT ? "left" : "right" );
    const std::string team_marker = "_" + our_name + "_vs_";

    DIR * dirp = ::opendir( ga->mGameAnalysisLogDir.c_str() );
    if ( ! dirp )
    {
        return false;
    }

    std::string best_path;
    time_t best_mtime = 0;

    for ( struct dirent * ent = ::readdir( dirp ); ent; ent = ::readdir( dirp ) )
    {
        if ( ent->d_name[0] == '.' )
        {
            continue;
        }

        const std::string name( ent->d_name );
        if ( name.compare( 0, 6, "match_" ) != 0 )
        {
            continue;
        }

        if ( name.find( team_marker ) == std::string::npos
             || name.size() < side_suffix.size()
             || name.compare( name.size() - side_suffix.size(),
                              side_suffix.size(),
                              side_suffix ) != 0 )
        {
            continue;
        }

        const std::string candidate = ga->mGameAnalysisLogDir + "/" + name;
        struct stat st;
        if ( stat( candidate.c_str(), &st ) != 0
             || ! S_ISDIR( st.st_mode ) )
        {
            continue;
        }

        if ( st.st_mtime >= best_mtime )
        {
            best_mtime = st.st_mtime;
            best_path = candidate;
        }
    }

    ::closedir( dirp );

    if ( best_path.empty() )
    {
        return false;
    }

    M_match_dir = best_path;
    M_match_ready = true;
    return true;
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisLogger::createMatchDir( const rcsc::WorldModel & wm )
{
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    if ( ! ga )
    {
        return false;
    }

    M_match_start_unix = std::time( nullptr );
    M_match_start_iso = formatIsoLocal( M_match_start_unix );

    char time_buf[32];
    std::tm tm_buf;
#if defined( _WIN32 )
    localtime_s( &tm_buf, &M_match_start_unix );
#else
    localtime_r( &M_match_start_unix, &tm_buf );
#endif
    std::strftime( time_buf, sizeof( time_buf ), "%Y%m%d_%H%M%S", &tm_buf );

    const std::string our_name = sanitizeName( wm.ourTeamName() );
    const std::string their_name = sanitizeName( wm.theirTeamName() );
    const char * side = ( wm.ourSide() == rcsc::LEFT ? "left" : "right" );

    M_match_dir = ga->mGameAnalysisLogDir
        + "/match_"
        + time_buf
        + "_"
        + our_name
        + "_vs_"
        + their_name
        + "_"
        + side;

    if ( ! mkdirRecursive( ga->mGameAnalysisLogDir )
         || ! mkdirRecursive( M_match_dir ) )
    {
        M_match_dir.clear();
        return false;
    }

    M_match_ready = true;
    return true;
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisLogger::ensureMatchDir( const rcsc::WorldModel & wm )
{
    if ( M_match_ready )
    {
        return true;
    }

    if ( wm.self().unum() == 1 )
    {
        return createMatchDir( wm );
    }

    return tryAttachExistingMatchDir( wm );
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisLogger::ensureMatchDirForPlayer( const rcsc::WorldModel & wm )
{
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    if ( ! ga || ! ga->mEnableGameAnalysisLog )
    {
        return false;
    }

    M_enabled = true;
    return ensureMatchDir( wm );
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisLogger::appendPlayerShootLine( const rcsc::WorldModel & wm,
                                           const char * json_line )
{
    if ( ! M_match_ready || M_match_dir.empty() )
    {
        return false;
    }

    char filename[32];
    std::snprintf( filename, sizeof( filename ),
                   "player_%02d_shoot.jsonl",
                   wm.self().unum() );
    return appendJsonLine( filename, json_line );
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisLogger::appendPlayerDecisionLine( const rcsc::WorldModel & wm,
                                              const char * json_line )
{
    if ( ! M_match_ready || M_match_dir.empty() )
    {
        return false;
    }

    char filename[32];
    std::snprintf( filename, sizeof( filename ),
                   "player_%02d_decision.jsonl",
                   wm.self().unum() );
    return appendJsonLine( filename, json_line );
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisLogger::appendSupportAnalysisLine( const rcsc::WorldModel & wm,
                                               const char * json_line )
{
    if ( ! ensureMatchDirForPlayer( wm ) )
    {
        return false;
    }
    return appendJsonLine( "support_analysis.jsonl", json_line );
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisLogger::appendProgressionAnalysisLine( const char * json_line )
{
    if ( ! M_match_ready || M_match_dir.empty() )
    {
        return false;
    }
    return appendJsonLine( "progression_analysis.jsonl", json_line );
}

namespace {

std::string
preSupportStatePath( const std::string & match_dir )
{
    return match_dir + "/p9_presupport_u10_state.json";
}

} // namespace

void
GameAnalysisLogger::writePreSupportU10SharedState( const rcsc::WorldModel & wm,
                                                   const bool active,
                                                   const int anchor_cycle,
                                                   const rcsc::Vector2D & target,
                                                   const bool reached,
                                                   const int cycles_to_reach,
                                                   const unsigned logged_followup_horizons,
                                                   const int p9_carrier_cycle,
                                                   const bool handoff_extended )
{
    if ( ! ensureMatchDirForPlayer( wm ) || M_match_dir.empty() )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "active" );
    writer.Bool( active );
    writer.Key( "anchor_cycle" );
    writer.Int( anchor_cycle );
    writer.Key( "target_x" );
    writer.Double( target.x );
    writer.Key( "target_y" );
    writer.Double( target.y );
    writer.Key( "reached" );
    writer.Bool( reached );
    writer.Key( "cycles_to_reach" );
    writer.Int( cycles_to_reach );
    writer.Key( "logged_followup_horizons" );
    writer.Uint( logged_followup_horizons );
    writer.Key( "p9_carrier_cycle" );
    writer.Int( p9_carrier_cycle );
    writer.Key( "handoff_extended" );
    writer.Bool( handoff_extended );
    writer.Key( "updated_cycle" );
    writer.Int( wm.time().cycle() );
    writer.EndObject();

    const std::string path = preSupportStatePath( M_match_dir );
    std::ofstream out( path.c_str() );
    if ( out )
    {
        out << buffer.GetString() << '\n';
    }
}

bool
GameAnalysisLogger::readPreSupportU10SharedState( const rcsc::WorldModel & wm,
                                                  bool & active,
                                                  int & anchor_cycle,
                                                  rcsc::Vector2D & target,
                                                  bool & reached,
                                                  int & cycles_to_reach,
                                                  unsigned & logged_followup_horizons,
                                                  int & p9_carrier_cycle,
                                                  bool & handoff_extended )
{
    active = false;
    anchor_cycle = 0;
    target = rcsc::Vector2D::INVALIDATED;
    reached = false;
    cycles_to_reach = -1;
    logged_followup_horizons = 0;
    p9_carrier_cycle = -1;
    handoff_extended = false;

    if ( ! ensureMatchDirForPlayer( wm ) || M_match_dir.empty() )
    {
        return false;
    }

    const std::string path = preSupportStatePath( M_match_dir );
    std::ifstream in( path.c_str() );
    if ( ! in )
    {
        return false;
    }

    std::string line;
    if ( ! std::getline( in, line ) || line.empty() )
    {
        return false;
    }

    rapidjson::Document doc;
    doc.Parse( line.c_str() );
    if ( doc.HasParseError() || ! doc.IsObject() )
    {
        return false;
    }

    if ( doc.HasMember( "active" ) && doc["active"].IsBool() )
    {
        active = doc["active"].GetBool();
    }
    if ( doc.HasMember( "anchor_cycle" ) && doc["anchor_cycle"].IsInt() )
    {
        anchor_cycle = doc["anchor_cycle"].GetInt();
    }
    if ( doc.HasMember( "target_x" ) && doc["target_x"].IsNumber()
         && doc.HasMember( "target_y" ) && doc["target_y"].IsNumber() )
    {
        target.assign( doc["target_x"].GetDouble(), doc["target_y"].GetDouble() );
    }
    if ( doc.HasMember( "reached" ) && doc["reached"].IsBool() )
    {
        reached = doc["reached"].GetBool();
    }
    if ( doc.HasMember( "cycles_to_reach" ) && doc["cycles_to_reach"].IsInt() )
    {
        cycles_to_reach = doc["cycles_to_reach"].GetInt();
    }
    if ( doc.HasMember( "logged_followup_horizons" ) && doc["logged_followup_horizons"].IsUint() )
    {
        logged_followup_horizons = doc["logged_followup_horizons"].GetUint();
    }
    if ( doc.HasMember( "p9_carrier_cycle" ) && doc["p9_carrier_cycle"].IsInt() )
    {
        p9_carrier_cycle = doc["p9_carrier_cycle"].GetInt();
    }
    if ( doc.HasMember( "handoff_extended" ) && doc["handoff_extended"].IsBool() )
    {
        handoff_extended = doc["handoff_extended"].GetBool();
    }
    return true;
}

void
GameAnalysisLogger::updatePreSupportU10FollowupHorizons( const rcsc::WorldModel & wm,
                                                       const unsigned logged_followup_horizons )
{
    bool active = false;
    int anchor_cycle = 0;
    rcsc::Vector2D target;
    bool reached = false;
    int cycles_to_reach = -1;
    unsigned logged = 0;
    int p9_carrier_cycle = -1;
    bool handoff_extended = false;
    if ( ! readPreSupportU10SharedState( wm,
                                         active,
                                         anchor_cycle,
                                         target,
                                         reached,
                                         cycles_to_reach,
                                         logged,
                                         p9_carrier_cycle,
                                         handoff_extended ) )
    {
        return;
    }
    writePreSupportU10SharedState( wm,
                                   active,
                                   anchor_cycle,
                                   target,
                                   reached,
                                   cycles_to_reach,
                                   logged_followup_horizons,
                                   p9_carrier_cycle,
                                   handoff_extended );
}

std::string
u11ShortEscapeStatePath( const std::string & match_dir )
{
    return match_dir + "/p9_u11_short_escape_state.json";
}

void
GameAnalysisLogger::writeU11ShortEscapeSharedState( const rcsc::WorldModel & wm,
                                                    const bool active,
                                                    const int anchor_cycle,
                                                    const rcsc::Vector2D & target,
                                                    const bool reached,
                                                    const int cycles_to_reach,
                                                    const unsigned logged_followup_horizons,
                                                    const int p9_carrier_cycle,
                                                    const bool handoff_extended )
{
    if ( ! ensureMatchDirForPlayer( wm ) || M_match_dir.empty() )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "active" );
    writer.Bool( active );
    writer.Key( "anchor_cycle" );
    writer.Int( anchor_cycle );
    writer.Key( "target_x" );
    writer.Double( target.x );
    writer.Key( "target_y" );
    writer.Double( target.y );
    writer.Key( "reached" );
    writer.Bool( reached );
    writer.Key( "cycles_to_reach" );
    writer.Int( cycles_to_reach );
    writer.Key( "logged_followup_horizons" );
    writer.Uint( logged_followup_horizons );
    writer.Key( "p9_carrier_cycle" );
    writer.Int( p9_carrier_cycle );
    writer.Key( "handoff_extended" );
    writer.Bool( handoff_extended );
    writer.Key( "updated_cycle" );
    writer.Int( wm.time().cycle() );
    writer.EndObject();

    const std::string path = u11ShortEscapeStatePath( M_match_dir );
    std::ofstream out( path.c_str() );
    if ( out )
    {
        out << buffer.GetString() << '\n';
    }
}

bool
GameAnalysisLogger::readU11ShortEscapeSharedState( const rcsc::WorldModel & wm,
                                                   bool & active,
                                                   int & anchor_cycle,
                                                   rcsc::Vector2D & target,
                                                   bool & reached,
                                                   int & cycles_to_reach,
                                                   unsigned & logged_followup_horizons,
                                                   int & p9_carrier_cycle,
                                                   bool & handoff_extended )
{
    active = false;
    anchor_cycle = 0;
    target = rcsc::Vector2D::INVALIDATED;
    reached = false;
    cycles_to_reach = -1;
    logged_followup_horizons = 0;
    p9_carrier_cycle = -1;
    handoff_extended = false;

    if ( ! ensureMatchDirForPlayer( wm ) || M_match_dir.empty() )
    {
        return false;
    }

    const std::string path = u11ShortEscapeStatePath( M_match_dir );
    std::ifstream in( path.c_str() );
    if ( ! in )
    {
        return false;
    }

    std::string line;
    if ( ! std::getline( in, line ) || line.empty() )
    {
        return false;
    }

    rapidjson::Document doc;
    doc.Parse( line.c_str() );
    if ( doc.HasParseError() || ! doc.IsObject() )
    {
        return false;
    }

    if ( doc.HasMember( "active" ) && doc["active"].IsBool() )
    {
        active = doc["active"].GetBool();
    }
    if ( doc.HasMember( "anchor_cycle" ) && doc["anchor_cycle"].IsInt() )
    {
        anchor_cycle = doc["anchor_cycle"].GetInt();
    }
    if ( doc.HasMember( "target_x" ) && doc["target_x"].IsNumber()
         && doc.HasMember( "target_y" ) && doc["target_y"].IsNumber() )
    {
        target.assign( doc["target_x"].GetDouble(), doc["target_y"].GetDouble() );
    }
    if ( doc.HasMember( "reached" ) && doc["reached"].IsBool() )
    {
        reached = doc["reached"].GetBool();
    }
    if ( doc.HasMember( "cycles_to_reach" ) && doc["cycles_to_reach"].IsInt() )
    {
        cycles_to_reach = doc["cycles_to_reach"].GetInt();
    }
    if ( doc.HasMember( "logged_followup_horizons" )
         && doc["logged_followup_horizons"].IsUint() )
    {
        logged_followup_horizons = doc["logged_followup_horizons"].GetUint();
    }
    if ( doc.HasMember( "p9_carrier_cycle" ) && doc["p9_carrier_cycle"].IsInt() )
    {
        p9_carrier_cycle = doc["p9_carrier_cycle"].GetInt();
    }
    if ( doc.HasMember( "handoff_extended" ) && doc["handoff_extended"].IsBool() )
    {
        handoff_extended = doc["handoff_extended"].GetBool();
    }
    return true;
}

void
GameAnalysisLogger::updateU11ShortEscapeFollowupHorizons( const rcsc::WorldModel & wm,
                                                          const unsigned logged_followup_horizons )
{
    bool active = false;
    int anchor_cycle = 0;
    rcsc::Vector2D target;
    bool reached = false;
    int cycles_to_reach = -1;
    unsigned logged = 0;
    int p9_carrier_cycle = -1;
    bool handoff_extended = false;
    if ( ! readU11ShortEscapeSharedState( wm,
                                          active,
                                          anchor_cycle,
                                          target,
                                          reached,
                                          cycles_to_reach,
                                          logged,
                                          p9_carrier_cycle,
                                          handoff_extended ) )
    {
        return;
    }
    writeU11ShortEscapeSharedState( wm,
                                    active,
                                    anchor_cycle,
                                    target,
                                    reached,
                                    cycles_to_reach,
                                    logged_followup_horizons,
                                    p9_carrier_cycle,
                                    handoff_extended );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisLogger::writeMatchMeta( const rcsc::WorldModel & wm )
{
    if ( M_meta_written )
    {
        if ( ! M_opponent_update_written
             && M_logged_opponent.empty()
             && wm.theirTeamName().length() > 0 )
        {
            writeMatchMetaUpdate( wm );
        }
        return;
    }

    const std::string opponent = wm.theirTeamName();
    if ( opponent.empty()
         && wm.time().cycle() < META_OPPONENT_WAIT_MAX_CYCLE )
    {
        return;
    }

    const Setting * setting = Setting::i();
    const GameAnalysisSetting * ga = setting->mGameAnalysis;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "match_meta" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "match_start_unix" );
    writer.Int64( static_cast< long long >( M_match_start_unix ) );
    writer.Key( "match_start_iso" );
    writer.String( M_match_start_iso.c_str() );
    writer.Key( "team" );
    writer.String( wm.ourTeamName().c_str() );
    writer.Key( "opponent" );
    writer.String( opponent.c_str() );
    writer.Key( "side" );
    writer.String( wm.ourSide() == rcsc::LEFT ? "left" : "right" );
    writer.Key( "settings_file" );
    writer.String( setting->mJsonPath.c_str() );
    writer.Key( "formation" );
    writer.String( setting->mStrategySetting->mFormation.c_str() );
    writer.Key( "team_tactic" );
    writer.String( setting->mStrategySetting->mTeamTactic.c_str() );
    appendMatchSettingsFields( writer, setting, ga );
    appendServerParamFields( writer );
    writer.EndObject();

    if ( appendJsonLine( "match_meta.jsonl", buffer.GetString() ) )
    {
        M_meta_written = true;
        M_logged_opponent = opponent;
        if ( ! opponent.empty() )
        {
            M_opponent_update_written = true;
        }
    }
}

/*-------------------------------------------------------------------*/

void
GameAnalysisLogger::writeMatchMetaUpdate( const rcsc::WorldModel & wm )
{
    if ( M_opponent_update_written )
    {
        return;
    }

    const std::string opponent = wm.theirTeamName();
    if ( opponent.empty() )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "match_meta_update" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "match_start_unix" );
    writer.Int64( static_cast< long long >( M_match_start_unix ) );
    writer.Key( "match_start_iso" );
    writer.String( M_match_start_iso.c_str() );
    writer.Key( "opponent" );
    writer.String( opponent.c_str() );
    writer.EndObject();

    if ( appendJsonLine( "match_meta.jsonl", buffer.GetString() ) )
    {
        M_opponent_update_written = true;
        M_logged_opponent = opponent;
    }
}

/*-------------------------------------------------------------------*/

void
GameAnalysisLogger::writeCycleSnapshot( const rcsc::WorldModel & wm )
{
    const int cycle = wm.time().cycle();

    if ( cycle == 0
         && ! gameAnalysisPositionValid( wm.self().pos() ) )
    {
        return;
    }

    if ( cycle - M_last_snapshot_cycle < M_snapshot_interval )
    {
        return;
    }

    M_last_snapshot_cycle = cycle;

    int our_score = 0;
    int their_score = 0;
    gameAnalysisScores( wm, our_score, their_score );

    const rcsc::Vector2D ball_pos = wm.ball().pos();
    const rcsc::Vector2D ball_vel = wm.ball().vel();
    const GameAnalysisFieldZone zone = gameAnalysisFieldZone( wm );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "cycle_snapshot" );
    writer.Key( "cycle" );
    writer.Int( cycle );
    writer.Key( "play_mode" );
    writer.String( gameAnalysisPlayModeString( wm.gameMode() ).c_str() );
    writer.Key( "side" );
    writer.String( wm.ourSide() == rcsc::LEFT ? "left" : "right" );
    writer.Key( "score_us" );
    writer.Int( our_score );
    writer.Key( "score_them" );
    writer.Int( their_score );
    writeVec2( writer, "ball_pos", ball_pos );
    writeVec2( writer, "ball_vel", ball_vel );
    writeSelfPos( writer, wm.self().pos() );
    const bool internal_final_third = gameAnalysisIsFinalThird( wm );

    writer.Key( "field_zone" );
    writer.String( gameAnalysisFieldZoneString( zone ).c_str() );
    writer.Key( "world_model_frame" );
    writer.String( gameAnalysisWorldModelFrame() );
    writer.Key( "internal_ball_in_final_third" );
    writer.Bool( internal_final_third );
    writer.Key( "internal_field_zone" );
    writer.String( gameAnalysisFieldZoneString( zone ).c_str() );
    writer.Key( "final_third" );
    writer.Bool( internal_final_third );

    if ( ! wm.teammatesFromBall().empty()
         && wm.teammatesFromBall().front() )
    {
        const rcsc::PlayerObject * tm = wm.teammatesFromBall().front();
        writer.Key( "nearest_teammate_to_ball" );
        writer.StartObject();
        writer.Key( "unum" );
        writer.Int( tm->unum() );
        writer.Key( "dist" );
        writer.Double( tm->distFromBall() );
        writeVec2( writer, "pos", tm->pos() );
        writer.EndObject();
    }

    if ( ! wm.opponentsFromBall().empty()
         && wm.opponentsFromBall().front() )
    {
        const rcsc::PlayerObject * opp = wm.opponentsFromBall().front();
        writer.Key( "nearest_opponent_to_ball" );
        writer.StartObject();
        writer.Key( "unum" );
        writer.Int( opp->unum() );
        writer.Key( "dist" );
        writer.Double( opp->distFromBall() );
        writeVec2( writer, "pos", opp->pos() );
        writer.EndObject();
    }

    writer.EndObject();

    appendJsonLine( "cycle_snapshot.jsonl", buffer.GetString() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisLogger::writeOffensiveSupportSnapshot( const rcsc::WorldModel & wm )
{
    const rcsc::Vector2D ball_pos = wm.ball().pos();
    if ( ball_pos.x <= 0.0 && ! gameAnalysisIsFinalThird( wm ) )
    {
        return;
    }

    const PossessionCarrier carrier = detectPossessionCarrier( wm );
    if ( ! carrier.valid || ! carrier.pos.isValid() )
    {
        return;
    }

    if ( ! carrier.kickable_by_us
         && ( wm.time().cycle() % SUPPORT_POSSESSION_INTERVAL ) != 0 )
    {
        return;
    }

    int our_score = 0;
    int their_score = 0;
    gameAnalysisScores( wm, our_score, their_score );

    const GameAnalysisFieldZone zone = gameAnalysisFieldZone( wm );
    const char * carrier_lane = gameAnalysisAttackLaneFromPos( carrier.pos );
    const double carrier_dist_to_goal = gameAnalysisDistToGoal( wm, carrier.pos );

    int teammates_ahead = 0;
    int teammates_ahead_central = 0;
    int teammates_within_15m = 0;
    int safe_forward_pass_options = 0;
    int backward_pass_options = 0;

    std::vector< double > teammate_xs;
    std::vector< double > attacker_xs;
    std::vector< double > support_distances;
    std::vector< double > support_line_xs;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "offensive_support_snapshot" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "play_mode" );
    writer.String( gameAnalysisPlayModeString( wm.gameMode() ).c_str() );
    writer.Key( "team_side" );
    writer.String( wm.ourSide() == rcsc::LEFT ? "left" : "right" );
    writer.Key( "score_us" );
    writer.Int( our_score );
    writer.Key( "score_them" );
    writer.Int( their_score );
    writeVec2( writer, "ball_pos", ball_pos );
    writer.Key( "ball_lane" );
    writer.String( gameAnalysisAttackLaneFromPos( ball_pos ) );
    writer.Key( "ball_carrier_unum" );
    writer.Int( carrier.unum );
    writeVec2( writer, "ball_carrier_pos", carrier.pos );
    writer.Key( "ball_carrier_lane" );
    writer.String( carrier_lane );
    writer.Key( "ball_carrier_dist_to_goal" );
    writer.Double( carrier_dist_to_goal );
    writer.Key( "ball_carrier_dist_to_ball" );
    writer.Double( carrier.dist_to_ball );
    writer.Key( "likely_possession_reason" );
    writer.String( carrier.reason ? carrier.reason : "unknown" );
    writer.Key( "kickable_by_us" );
    writer.Bool( carrier.kickable_by_us );
    writer.Key( "internal_field_zone" );
    writer.String( gameAnalysisFieldZoneString( zone ).c_str() );
    writer.Key( "final_third" );
    writer.Bool( gameAnalysisIsFinalThird( wm ) );

    writer.Key( "teammates" );
    writer.StartArray();
    for ( int unum = 2; unum <= 11; ++unum )
    {
        if ( unum == carrier.unum )
        {
            continue;
        }

        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }

        const rcsc::Vector2D pos = tm->pos();
        const char * lane = gameAnalysisAttackLaneFromPos( pos );
        const double dist_to_goal = gameAnalysisDistToGoal( wm, pos );
        const double x_diff = pos.x - carrier.pos.x;
        const double y_diff = pos.y - carrier.pos.y;
        const bool ahead_of_ball = x_diff > 1.0;
        const bool central_or_half_space = isCentralOrHalfSpaceLane( lane );
        const double nearest_opp_dist = nearestOpponentToPoint( wm, pos );
        const double pass_distance = carrier.pos.dist( pos );
        const double pass_angle_deg
            = std::atan2( y_diff, x_diff ) * 180.0 / 3.14159265358979323846;
        const bool forward_support_option
            = ahead_of_ball
              && central_or_half_space
              && pass_distance <= SUPPORT_FORWARD_PASS_MAX_DIST
              && nearest_opp_dist >= SUPPORT_SAFE_FORWARD_OPP_DIST;
        const bool backward_safety_option
            = x_diff < -1.0
              && pass_distance <= SUPPORT_FORWARD_PASS_MAX_DIST
              && nearest_opp_dist >= SUPPORT_SAFE_BACKWARD_OPP_DIST;

        if ( ahead_of_ball )
        {
            ++teammates_ahead;
        }
        if ( ahead_of_ball && central_or_half_space )
        {
            ++teammates_ahead_central;
        }
        if ( pass_distance <= 15.0 )
        {
            ++teammates_within_15m;
            support_line_xs.push_back( pos.x );
        }
        if ( forward_support_option )
        {
            ++safe_forward_pass_options;
        }
        if ( backward_safety_option )
        {
            ++backward_pass_options;
        }

        teammate_xs.push_back( pos.x );
        support_distances.push_back( pass_distance );
        if ( unum == 9 || unum == 10 || unum == 11 )
        {
            attacker_xs.push_back( pos.x );
        }

        writer.StartObject();
        writer.Key( "unum" );
        writer.Int( unum );
        writeVec2( writer, "pos", pos );
        writer.Key( "lane" );
        writer.String( lane );
        writer.Key( "dist_to_goal" );
        writer.Double( dist_to_goal );
        writer.Key( "x_diff_from_carrier" );
        writer.Double( x_diff );
        writer.Key( "y_diff_from_carrier" );
        writer.Double( y_diff );
        writer.Key( "ahead_of_ball" );
        writer.Bool( ahead_of_ball );
        writer.Key( "central_or_half_space" );
        writer.Bool( central_or_half_space );
        writer.Key( "forward_support_option" );
        writer.Bool( forward_support_option );
        writer.Key( "backward_safety_option" );
        writer.Bool( backward_safety_option );
        writer.Key( "nearest_opponent_dist" );
        writer.Double( nearest_opp_dist );
        writer.Key( "pass_distance" );
        writer.Double( pass_distance );
        writer.Key( "pass_angle_deg" );
        writer.Double( pass_angle_deg );
        writer.EndObject();
    }
    writer.EndArray();

    std::sort( support_distances.begin(), support_distances.end() );
    writer.Key( "num_teammates_ahead_of_ball" );
    writer.Int( teammates_ahead );
    writer.Key( "num_teammates_ahead_central_half_space" );
    writer.Int( teammates_ahead_central );
    writer.Key( "num_teammates_within_15m_support_radius" );
    writer.Int( teammates_within_15m );
    writer.Key( "num_safe_forward_pass_options" );
    writer.Int( safe_forward_pass_options );
    writer.Key( "num_backward_pass_options" );
    writer.Int( backward_pass_options );
    if ( ! teammate_xs.empty() )
    {
        writer.Key( "team_attacking_line_max_teammate_x" );
        writer.Double( *std::max_element( teammate_xs.begin(), teammate_xs.end() ) );
        writer.Key( "team_attacking_line_median_teammate_x" );
        writer.Double( medianOf( teammate_xs ) );
    }
    if ( ! attacker_xs.empty() )
    {
        writer.Key( "team_attacking_line_median_attackers_x" );
        writer.Double( medianOf( attacker_xs ) );
    }
    writer.Key( "nearest_3_teammates_to_carrier" );
    writer.StartArray();
    for ( std::size_t i = 0; i < support_distances.size() && i < 3; ++i )
    {
        writer.Double( support_distances[i] );
    }
    writer.EndArray();

    if ( support_line_xs.empty() )
    {
        support_line_xs = teammate_xs;
    }
    if ( ! support_line_xs.empty() )
    {
        const double support_line_avg_x = averageOf( support_line_xs );
        writer.Key( "support_line_avg_x" );
        writer.Double( support_line_avg_x );
        writer.Key( "average_x_gap_from_carrier_to_support_line" );
        writer.Double( carrier.pos.x - support_line_avg_x );
    }

    writer.EndObject();

    appendJsonLine( "support_analysis.jsonl", buffer.GetString() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisLogger::writeSystemEvent( const rcsc::WorldModel & wm,
                                      const char * event_type )
{
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "system_event" );
    writer.Key( "event" );
    writer.String( event_type );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "play_mode" );
    writer.String( gameAnalysisPlayModeString( wm.gameMode() ).c_str() );
    writer.EndObject();

    appendJsonLine( "system_events.jsonl", buffer.GetString() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisLogger::onCycle( const rcsc::WorldModel & wm )
{
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    if ( ! ga || ! ga->mEnableGameAnalysisLog )
    {
        M_enabled = false;
        return;
    }

    M_enabled = true;
    M_snapshot_interval = ga->mGameAnalysisSnapshotInterval;
    if ( M_snapshot_interval < 1 )
    {
        M_snapshot_interval = 50;
    }

    if ( ! ensureMatchDir( wm ) )
    {
        return;
    }

    writeMatchMeta( wm );

    const int play_mode_type = static_cast< int >( wm.gameMode().type() );
    if ( M_last_play_mode_type >= 0
         && play_mode_type != M_last_play_mode_type )
    {
        writeSystemEvent( wm, "play_mode_change" );
    }
    M_last_play_mode_type = play_mode_type;

    writeCycleSnapshot( wm );
    writeOffensiveSupportSnapshot( wm );
    gameAnalysisProgressionOnCycle( wm );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisLogger::flush()
{
    // Append-and-close per line; nothing buffered.
}
