// -*-c++-*-

/*
 *Copyright:

 Copyright (C) Hiroki SHIMORA

 This code is free software; you can redistribute it and/or modify
 it under the terms of the GNU General Public License as published by
 the Free Software Foundation; either version 3, or (at your option)
 any later version.

 This code is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY; without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 GNU General Public License for more details.

 You should have received a copy of the GNU General Public License
 along with this code; see the file COPYING.  If not, write to
 the Free Software Foundation, 675 Mass Ave, Cambridge, MA 02139, USA.

 *EndCopyright:
 */

#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "action_chain_graph.h"
#include "cooperative_action.h"
#include "action_state_pair.h"
#include "field_analyzer.h"
#include "../strategy.h"
#include "hold_ball.h"
#include "../setting.h"
#include "../data_extractor/offensive_data_extractor_v1.h"
#include "sample_player.h"

#include <rcsc/player/player_agent.h>
#include <rcsc/common/server_param.h>
#include <rcsc/common/logger.h>
#include <rcsc/time/timer.h>
#include <rcsc/player/intercept_table.h>
#include <rcsc/player/player_object.h>
#include <rcsc/game_mode.h>
#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_chain_shoot_trace.h"
#include "../debug/game_analysis_chain_shoot_plan_followup.h"
#include "../debug/game_analysis_blocked_wing_inside_dribble_selection_trace.h"
#include "pass_to_9_trap_risk_penalty.h"
#include "center_inside_selection_preference.h"
#include "p9_wing_trap_dribble_penalty.h"
#include "p9_explicit_wing_cut_in_candidates.h"
#include "p9_u10_wing_escape_preference.h"
#include "chain_planned_second_step_shoot.h"
#include <string>
#include <cstring>
#include <sstream>
#include <queue>
#include <utility>
#include <limits>
#include <algorithm>
#include <cstdio>
#include <cmath>
#include <string>
#include <vector>

// #define DEBUG_PROFILE
// #define ACTION_CHAIN_DEBUG
// #define DEBUG_PAINT_EVALUATED_POINTS

//#define ACTION_CHAIN_LOAD_DEBUG
//#define DEBUG_COMPARE_SEARCH_TYPES

#ifdef ACTION_CHAIN_LOAD_DEBUG
#include <iostream>
#endif

using namespace rcsc;

size_t ActionChainGraph::DEFAULT_MAX_CHAIN_LENGTH = 3;
size_t ActionChainGraph::DEFAULT_MAX_EVALUATE_LIMIT = 2000;

std::vector< SimpleActionValue > ActionChainGraph::S_evaluated_points;


namespace {

const double HEAT_COLOR_SCALE = 128.0;
const double HEAT_COLOR_PERIOD = 2.0 * M_PI;

inline
int
heat_color( const double & x )
{
    //return std::floor( ( std::cos( x ) + 1.0 ) * HEAT_COLOR_SCALE );
    return static_cast< int >( std::floor( ( std::cos( x ) + 1.0 ) * HEAT_COLOR_SCALE ) );
}

inline
void
debug_paint_evaluate_color( const Vector2D & pos,
                            const double & value,
                            const int & index,
                            const double & min,
                            const double & max )
{
    double position = ( value - min ) / ( max - min );
    if ( position < 0.0 ) position = -position;
    if ( position > 2.0 ) position = std::fmod( position, 2.0 );
    if ( position > 1.0 ) position = 1.0 - ( position - 1.0 );

    double shift = 0.5 * position + 1.7 * ( 1.0 - position );
    double x = shift + position * HEAT_COLOR_PERIOD;

    int r = heat_color( x );
    int g = heat_color( x + M_PI*0.5 );
    int b = heat_color( x + M_PI );

    // dlog.addText( Logger::ACTION_CHAIN,
    //               "(paint) (%.2f %.2f) eval=%f -> %d %d %d",
    //               pos.x, pos.y, value, r, g, b );
    char str[16];
    snprintf( str, 16, "%d,%.1f", index, value );
    dlog.addMessage( Logger::ACTION_CHAIN,
                     pos, str, "#ffffff" );
    dlog.addRect( Logger::ACTION_CHAIN,
                  pos.x - 0.1, pos.y - 0.1, 0.2, 0.2,
                  r, g, b, true );
}

inline
bool
is_safe_first_step_candidate( const ActionStatePair & pair )
{
    return pair.action().safeWithNoise() && pair.action().danger() <= 0;
}

inline
bool
is_wing_lane( const Vector2D & point )
{
    return point.isValid() && std::fabs( point.y ) >= 20.0;
}

inline
bool
is_center_or_allowed_half_space( const Vector2D & point,
                                 const double max_abs_y,
                                 const bool allow_half_space )
{
    if ( ! point.isValid() )
    {
        return false;
    }

    const double abs_y = std::fabs( point.y );
    if ( abs_y > max_abs_y )
    {
        return false;
    }
    if ( abs_y < 10.0 )
    {
        return true;
    }
    return allow_half_space && abs_y < 20.0;
}

const ActionChainFirstStepCandidate *
find_first_step_candidate_for_action(
    const std::vector< ActionChainFirstStepCandidate > & candidates,
    const CooperativeAction & action )
{
    const ActionChainFirstStepCandidate * best_match = 0;

    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator
              it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        const CooperativeAction & candidate = it->pair.action();
        if ( candidate.category() != action.category() )
        {
            continue;
        }
        if ( candidate.kickCount() != action.kickCount() )
        {
            continue;
        }
        if ( candidate.targetPlayerUnum() != action.targetPlayerUnum() )
        {
            continue;
        }
        if ( candidate.targetPoint().isValid() != action.targetPoint().isValid() )
        {
            continue;
        }
        if ( candidate.targetPoint().isValid()
             && candidate.targetPoint().dist( action.targetPoint() ) > 0.2 )
        {
            continue;
        }
        if ( best_match == 0 || it->evaluation > best_match->evaluation )
        {
            best_match = &(*it);
        }
    }

    return best_match;
}

bool
raw_best_tiebreak_action_enabled( const CooperativeAction & action,
                                  const ChainActionSetting * setting )
{
    if ( action.category() == CooperativeAction::Pass )
    {
        return setting->mCentralLaneRawBestApplyToPass;
    }
    if ( action.category() == CooperativeAction::Dribble )
    {
        return setting->mCentralLaneRawBestApplyToDribble;
    }
    return false;
}

bool
centrality_reward_action_enabled( const CooperativeAction & action,
                                  const ChainActionSetting * setting )
{
    if ( ! setting )
    {
        return false;
    }
    if ( action.category() == CooperativeAction::Pass )
    {
        return setting->mCentralityRewardApplyToPass;
    }
    if ( action.category() == CooperativeAction::Dribble )
    {
        return setting->mCentralityRewardApplyToDribble;
    }
    return false;
}

bool
approach_central_lane_reward_action_enabled( const CooperativeAction & action,
                                             const ChainActionSetting * setting )
{
    if ( ! setting )
    {
        return false;
    }
    if ( action.category() == CooperativeAction::Pass )
    {
        return setting->mApproachCentralLaneRewardApplyToPass;
    }
    if ( action.category() == CooperativeAction::Dribble )
    {
        return setting->mApproachCentralLaneRewardApplyToDribble;
    }
    return false;
}

Vector2D
centrality_reward_point( const ActionStatePair & pair )
{
    if ( pair.action().targetPoint().isValid() )
    {
        return pair.action().targetPoint();
    }
    return pair.state().ball().pos();
}

bool
state_has_shootable_bonus( const PredictState & state,
                           const WorldModel & wm )
{
    const AbstractPlayerObject * holder = state.ballHolder();
    if ( ! holder )
    {
        return false;
    }

    const AbstractPlayerObject::Cont opponents
        = state.getPlayers( new OpponentOrUnknownPlayerPredicate( state.ourSide() ) );
    const bool is_self = holder->unum() == state.self().unum();
    const double shoot_potential
        = ( wm.gameMode().isPenaltyKickMode()
            ? FieldAnalyzer::penalty_can_shoot_from( is_self,
                                                     holder->pos(),
                                                     opponents,
                                                     PredictState::VALID_PLAYER_THRESHOLD )
            : FieldAnalyzer::can_shoot_from( is_self,
                                             holder->pos(),
                                             opponents,
                                             PredictState::VALID_PLAYER_THRESHOLD ) );
    return shoot_potential > 0.0;
}

bool
is_approach_central_lane( const Vector2D & point,
                          const ChainActionSetting * setting )
{
    if ( ! setting || ! point.isValid() )
    {
        return false;
    }

    const double abs_y = std::fabs( point.y );
    if ( abs_y < 10.0 )
    {
        return setting->mApproachCentralLaneRewardAllowCenter;
    }
    if ( abs_y < 20.0 )
    {
        return setting->mApproachCentralLaneRewardAllowHalfSpace;
    }
    return false;
}

double
compute_approach_central_lane_reward( const ActionStatePair & pair,
                                      const WorldModel & wm,
                                      const ChainActionSetting * setting,
                                      bool * reward_enabled,
                                      bool * reward_applied,
                                      double * candidate_abs_y,
                                      double * candidate_x,
                                      double * self_x )
{
    if ( reward_enabled )
    {
        *reward_enabled = false;
    }
    if ( reward_applied )
    {
        *reward_applied = false;
    }
    if ( candidate_abs_y )
    {
        *candidate_abs_y = -1.0;
    }
    if ( candidate_x )
    {
        *candidate_x = -1.0e10;
    }
    if ( self_x )
    {
        *self_x = wm.self().pos().x;
    }

    const Vector2D point = centrality_reward_point( pair );
    if ( point.isValid() )
    {
        if ( candidate_abs_y )
        {
            *candidate_abs_y = std::fabs( point.y );
        }
        if ( candidate_x )
        {
            *candidate_x = point.x;
        }
    }

    if ( ! setting
         || ! setting->mUseApproachCentralLaneReward
         || wm.gameMode().type() != GameMode::PlayOn
         || ! approach_central_lane_reward_action_enabled( pair.action(), setting ) )
    {
        return 0.0;
    }

    if ( reward_enabled )
    {
        *reward_enabled = true;
    }
    if ( ! point.isValid()
         || ! is_approach_central_lane( point, setting )
         || state_has_shootable_bonus( pair.state(), wm ) )
    {
        return 0.0;
    }

    const bool self_in_zone
        = wm.self().pos().x > setting->mApproachCentralLaneRewardMinSelfX;
    const bool target_in_zone
        = point.x > setting->mApproachCentralLaneRewardMinTargetX;
    if ( ! self_in_zone && ! target_in_zone )
    {
        return 0.0;
    }

    const double reward = setting->mApproachCentralLaneRewardBonus;
    if ( reward_applied && reward > 1.0e-6 )
    {
        *reward_applied = true;
    }
    return reward;
}

double
compute_centrality_reward( const ActionStatePair & pair,
                           const WorldModel & wm,
                           const ChainActionSetting * setting,
                           bool * reward_enabled,
                           bool * reward_applied,
                           double * candidate_abs_y,
                           double * candidate_x )
{
    if ( reward_enabled )
    {
        *reward_enabled = false;
    }
    if ( reward_applied )
    {
        *reward_applied = false;
    }
    if ( candidate_abs_y )
    {
        *candidate_abs_y = -1.0;
    }
    if ( candidate_x )
    {
        *candidate_x = -1.0e10;
    }
    const Vector2D point = centrality_reward_point( pair );
    if ( point.isValid() )
    {
        if ( candidate_abs_y )
        {
            *candidate_abs_y = std::fabs( point.y );
        }
        if ( candidate_x )
        {
            *candidate_x = point.x;
        }
    }
    if ( ! setting
         || ! setting->mUseCentralityRewardEvaluator
         || wm.gameMode().type() != GameMode::PlayOn
         || ! centrality_reward_action_enabled( pair.action(), setting ) )
    {
        return 0.0;
    }

    if ( reward_enabled )
    {
        *reward_enabled = true;
    }
    if ( ! point.isValid() )
    {
        return 0.0;
    }
    const double abs_y = std::fabs( point.y );

    if ( point.x <= setting->mCentralityRewardStartX
         || abs_y <= setting->mCentralityRewardTargetAbsY
         || abs_y >= setting->mCentralityRewardMaxAbsY
         || state_has_shootable_bonus( pair.state(), wm ) )
    {
        return 0.0;
    }

    const double denom
        = setting->mCentralityRewardMaxAbsY - setting->mCentralityRewardTargetAbsY;
    if ( denom <= 1.0e-6 )
    {
        return 0.0;
    }

    const double raw
        = ( setting->mCentralityRewardMaxAbsY - abs_y ) / denom;
    const double clamped = std::max( 0.0, std::min( 1.0, raw ) );
    const double reward = setting->mCentralityRewardMaxBonus * clamped;
    if ( reward_applied && reward > 1.0e-6 )
    {
        *reward_applied = true;
    }
    return reward;
}

double
first_step_candidate_score_or( const std::vector< ActionChainFirstStepCandidate > & candidates,
                               const CooperativeAction & action,
                               const double fallback )
{
    const ActionChainFirstStepCandidate * match
        = find_first_step_candidate_for_action( candidates, action );
    return match ? match->evaluation : fallback;
}

}


/*-------------------------------------------------------------------*/
/*!

 */
ActionChainGraph::ActionChainGraph( const FieldEvaluator::ConstPtr & evaluator,
                                    const ActionGenerator::ConstPtr & generator)
    : M_evaluator( evaluator ),
      M_action_generator( generator ),
      M_chain_count( 0 ),
      M_best_chain_count( 0 ),
      M_raw_original_chain(),
      M_danger_evaluation_enabled( true ),
      M_central_raw_tiebreak_enabled( false ),
      M_central_raw_tiebreak_applied( false ),
      M_central_raw_tiebreak_score_margin( 0.0 ),
      M_raw_original_evaluation( -std::numeric_limits< double >::max() ),
      M_raw_best_chain(),
      M_raw_best_evaluation( -std::numeric_limits< double >::max() ),
      M_best_chain(),
      M_best_evaluation( -std::numeric_limits< double >::max() ),
      M_final_choice_reason( "" )
{
    M_max_chain_length = static_cast<unsigned long >(Setting::i()->mChainAction->mChainDeph);
    M_max_evaluate_limit = Setting::i()->mChainAction->mChainNodeNumber;
    #ifdef DEBUG_PAINT_EVALUATED_POINTS
    S_evaluated_points.clear();
    S_evaluated_points.reserve( DEFAULT_MAX_EVALUATE_LIMIT + 1 );
    #endif
}

/*-------------------------------------------------------------------*/
/*!

 */

void ActionChainGraph::add_hold_to_result(const WorldModel & wm){
    const PredictState current_state( wm );

    PredictState::ConstPtr result_state( new PredictState( current_state, 1 ) );
    CooperativeAction::Ptr action( new HoldBall( wm.self().unum(),
                                                 wm.ball().pos(),
                                                 1,
                                                 "defaultHold" ) );
    action->setFinalAction( true );

    M_best_chain.push_back( ActionStatePair( action, result_state ) );

}

void ActionChainGraph::add_nosafe_to_result(){
    for(int i=0; i < M_best_chain_danger.size(); i++){
        M_best_chain.push_back(M_best_chain_danger[i]);
    }
}

void ActionChainGraph::add_onekick_to_result(){
    M_best_chain.clear();
    for(int i=0; i < M_result_one_kick.size(); i++){
        M_best_chain.push_back(M_result_one_kick[i]);
    }
}

void ActionChainGraph::add_onekick_nosafe_to_result(){
    M_best_chain.clear();
    for(int i=0; i < M_result_one_kick_danger.size(); i++){
        M_best_chain.push_back(M_result_one_kick_danger[i]);
    }
}
#include <vector>
void get_color(vector<pair<int, Vector2D>> all_target, vector<pair<int, double>> all_eval){
    if (all_target.size() == 0)
        return;
    double min_eval = all_eval[0].second;
    double max_eval = all_eval[0].second;
    for (auto &res:all_eval){
        double eval = res.second;
        if (eval > max_eval)
            max_eval = eval;
        if (eval < min_eval)
            min_eval = eval;
    }
    for (int i = 0; i < all_target.size(); i++){
        char num[8];
        snprintf(num, 8, "%d", all_target[i].first);
        dlog.addMessage(Logger::ACTION, all_target[i].second + Vector2D(0.1, 0.1), num);
        double eval = all_eval[i].second;
        int color = eval - min_eval;
        if (max_eval - min_eval > 0)
            color /= (max_eval - min_eval);
        dlog.addCircle(Logger::ACTION,all_target[i].second, 0.1,color * 255,0,0,true);
    }
}

bool ActionChainGraph::choose_better_action(bool choose_onkick){
    #ifdef ACTION_CHAIN_DEBUG
        dlog.addText(Logger::ACTION, "");
    #endif
    #ifdef ACTION_CHAIN_DEBUG
    vector<pair<int, Vector2D>> all_target;
    vector<pair<int, double>> all_eval;
    dlog.addText(Logger::ACTION, ">> Choose better action");
    #endif
    ActionStatePair best = M_best_chain[0];
    dlog.addRect(Logger::ACTION,best.action().targetPoint().x - 0.1, best.action().targetPoint().y - 0.1,0.2, 0.2,0,0,255, true);
    int best_i = 0;
    if(best.action().category() == CooperativeAction::Pass){
        int best_tm = std::min(best.action().M_tm_min_dif_cycle,5);
        int best_opp = best.action().M_opp_min_dif_cycle;
        int best_eval = best_tm + 10 * best_opp;
        for(int i=0;i<M_all_pass.size();i++){
            ActionStatePair tmp = M_all_pass[i];
            if(tmp.action().targetPlayerUnum() != M_best_chain[0].action().targetPlayerUnum()){
                continue;
            }
            if(tmp.action().targetPoint().dist(M_best_chain[0].action().targetPoint()) > 8){
                #ifdef ACTION_CHAIN_DEBUG
                dlog.addText(Logger::ACTION,"num %d:%d (%0.2f,%0.2f) > Cancel dist",i,tmp.action().index(),tmp.action().targetPoint().x,tmp.action().targetPoint().y);
                #endif
                continue;
            }
            if(choose_onkick && tmp.action().kickCount() > 1){
                #ifdef ACTION_CHAIN_DEBUG
                dlog.addText(Logger::ACTION,"num %d:%d (%0.2f,%0.2f) > Cancel for kick count",i,tmp.action().index(),tmp.action().targetPoint().x,tmp.action().targetPoint().y);
                #endif
                continue;
            }
            if(tmp.action().danger() > M_best_chain[0].action().danger()){
                #ifdef ACTION_CHAIN_DEBUG
                dlog.addCircle(Logger::ACTION, tmp.action().targetPoint(), 0.1,0,0,0,false);
                dlog.addText(Logger::ACTION,"num %d:%d (%0.2f,%0.2f) > Cancel more danger than best",i,tmp.action().index(),tmp.action().targetPoint().x,tmp.action().targetPoint().y);
                #endif
                continue;
            }
            if(tmp.action().safeWithNoise() != M_best_chain[0].action().safeWithNoise() && !tmp.action().safeWithNoise()){
                #ifdef ACTION_CHAIN_DEBUG
                dlog.addCircle(Logger::ACTION, tmp.action().targetPoint(), 0.1,0,0,0,false);
                dlog.addText(Logger::ACTION,"num %d:%d (%0.2f,%0.2f) > Cancel safe with noise",i,tmp.action().index(),tmp.action().targetPoint().x,tmp.action().targetPoint().y);
                #endif
                continue;
            }
            int tmp_opp = tmp.action().M_opp_min_dif_cycle;
            int tmp_tm = std::min(tmp.action().M_tm_min_dif_cycle,5);
            int eval = tmp_tm + 10 * tmp_opp;

            double thr = 0;
            if(best.action().description() == "strictThrough"
                    && (tmp.action().description() == "strictLead"
                        || tmp.action().description() == "strictDirect" )){
                if(best.action().kickCount() > 1
                        && tmp.action().kickCount() == 1){
                    thr = 10;
                }
            }else if(tmp.action().description() == "strictThrough"
                     && (best.action().description() == "strictLead"
                         || best.action().description() == "strictDirect" )){
                if(best.action().kickCount() == 1
                        && tmp.action().kickCount() > 1){
                    thr = -10;
                }
            }
            #ifdef ACTION_CHAIN_DEBUG
            all_eval.push_back(pair<int, double>(i, eval + thr));
            all_target.push_back(pair<int, Vector2D>(i, tmp.action().targetPoint()));
            dlog.addText(Logger::ACTION,"num %d:%d (%0.2f,%0.2f),tm:%d,opp:%d,eval:%d, ev+thr:%.1f",i,tmp.action().index(),tmp.action().targetPoint().x,tmp.action().targetPoint().y,tmp_tm,tmp_opp,eval, eval+thr);
            #endif
            if(eval + thr > best_eval){
                best_eval = eval;
                best = tmp;
                best_i = i;
            }
        }
        M_best_chain[0] = best;
        #ifdef ACTION_CHAIN_DEBUG
        dlog.addText(Logger::ACTION,"best is: %d index:%d", best_i, M_best_chain[0].action().index());
        dlog.addCircle(Logger::ACTION,best.action().targetPoint(), 0.05,0,0,250,true);
        get_color(all_target, all_eval);
        dlog.addRect(Logger::ACTION,best.action().targetPoint().x - 0.1, best.action().targetPoint().y - 0.1,0.2, 0.2,255,0,0, false);
        #endif
        return true;
    }else if(best.action().category() == CooperativeAction::Dribble){

        if(best.state().ball().pos().dist(Vector2D(52,-10)) < 10){
            double best_eval = best.state().ball().pos().x + std::max(0.0, 40 - best.state().ball().pos().dist(Vector2D(52,0)));
            for(int i=0;i<M_all_dribble.size();i++){
                ActionStatePair tmp = M_all_dribble[i];
                double eval = tmp.state().ball().pos().x + std::max(0.0, 40 - tmp.state().ball().pos().dist(Vector2D(52,0)));
                if(eval > best_eval){
                    best_eval = eval;
                    best = tmp;
                }
            }
        }else{
            int best_opp = best.action().M_opp_min_dif_cycle;
            int out_target = 0;
            if (best.action().targetPoint().absX() > 51.5 || best.action().targetPoint().absY() > 33)
                out_target = 3;
            else if (best.action().targetPoint().absX() > 50.5 || best.action().targetPoint().absY() > 32)
                out_target = 2;
            else if (best.action().targetPoint().absX() > 49.5 || best.action().targetPoint().absY() > 31)
                out_target = 1;
            int best_eval = 4 * best_opp - 4 * out_target;
            for(int i=0;i<M_all_dribble.size();i++){
                ActionStatePair tmp = M_all_dribble[i];
                if(tmp.action().targetPoint().dist(M_best_chain[0].action().targetPoint()) < 3 /*&& tmp.action().danger() <= M_result[0].action().danger() && tmp.action().safeWithNoise() == M_result[0].action().safeWithNoise()*/){
                    int tmp_opp = tmp.action().M_opp_min_dif_cycle;
                    int tmp_out_target = 0;
                    if (tmp.action().targetPoint().absX() > 51.5 || tmp.action().targetPoint().absY() > 33)
                        tmp_out_target = 3;
                    else if (tmp.action().targetPoint().absX() > 50.5 || tmp.action().targetPoint().absY() > 32)
                        tmp_out_target = 2;
                    else if (tmp.action().targetPoint().absX() > 48.5 || tmp.action().targetPoint().absY() > 31)
                        tmp_out_target = 1;
                    int eval = 4 * tmp_opp - 4 * tmp_out_target;
                    if(eval > best_eval){
                        best_eval = eval;
                        best = tmp;
                    }
                }
            }
        }

        M_best_chain[0] = best;
        return true;
    }
    return false;
}

bool
apply_central_lane_raw_best_tiebreak(
    std::vector< ActionStatePair > & chain,
    const std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
    const ChainActionSetting * setting,
    double * selected_score )
{
    if ( ! setting
         || ! setting->mUseCentralLaneRawBestTieBreak
         || chain.empty() )
    {
        return false;
    }

    const CooperativeAction & raw_best = chain.front().action();
    if ( ! raw_best_tiebreak_action_enabled( raw_best, setting ) )
    {
        return false;
    }
    if ( ! is_wing_lane( raw_best.targetPoint() ) )
    {
        return false;
    }

    const bool raw_is_safe = is_safe_first_step_candidate( chain.front() );
    const double raw_best_score
        = first_step_candidate_score_or( first_step_candidates,
                                         raw_best,
                                         ( selected_score ? *selected_score : -1.0e10 ) );
    const double min_score
        = raw_best_score - setting->mCentralLaneRawBestScoreMargin;

    const ActionChainFirstStepCandidate * best_replacement = 0;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator
              it = first_step_candidates.begin();
          it != first_step_candidates.end();
          ++it )
    {
        const CooperativeAction & candidate = it->pair.action();
        if ( ! raw_best_tiebreak_action_enabled( candidate, setting ) )
        {
            continue;
        }
        if ( raw_is_safe != is_safe_first_step_candidate( it->pair ) )
        {
            continue;
        }
        if ( ! is_center_or_allowed_half_space(
                 candidate.targetPoint(),
                 setting->mCentralLaneRawBestMaxAbsY,
                 setting->mCentralLaneRawBestAllowHalfSpace ) )
        {
            continue;
        }
        if ( it->evaluation + 1.0e-6 < min_score )
        {
            continue;
        }
        if ( best_replacement == 0
             || it->evaluation > best_replacement->evaluation )
        {
            best_replacement = &(*it);
        }
    }

    if ( ! best_replacement )
    {
        if ( selected_score )
        {
            *selected_score = raw_best_score;
        }
        return false;
    }

    chain.front() = best_replacement->pair;
    if ( selected_score )
    {
        *selected_score = best_replacement->evaluation;
    }
    return true;
}

struct CompactDefensiveLine {
    double line_x = -1000.0;
    double max_between_ball_and_goal_x = -1000.0;
    int between_ball_and_goal = 0;
    int compact_band = 0;
};

struct DefensiveLineAlternatives {
    double line_current_x = -1000.0;
    double line_nearest_ahead_x = -1000.0;
    double line_first_compact_band_x = -1000.0;
    double line_second_compact_band_x = -1000.0;
    double line_backline_min_x = -1000.0;
    double line_backline_median_x = -1000.0;
    double line_backline_max_x = -1000.0;
    double line_percentile_25_x = -1000.0;
    double line_percentile_50_x = -1000.0;
    double line_percentile_75_x = -1000.0;
    int opponents_ahead_count = 0;
    double opponents_ahead_x_min = -1000.0;
    double opponents_ahead_x_median = -1000.0;
    double opponents_ahead_x_max = -1000.0;
    int opponents_between_count = 0;
};

double
percentileFromSorted( const std::vector< double > & sorted_xs,
                        const double p )
{
    if ( sorted_xs.empty() )
    {
        return -1000.0;
    }
    const std::size_t idx
        = std::min( static_cast< std::size_t >( p * ( sorted_xs.size() - 1 ) ),
                    sorted_xs.size() - 1 );
    return sorted_xs[idx];
}

double
bandRepresentativeX( const std::vector< double > & band )
{
    if ( band.empty() )
    {
        return -1000.0;
    }
    double sum = 0.0;
    for ( std::vector< double >::const_iterator it = band.begin();
          it != band.end();
          ++it )
    {
        sum += *it;
    }
    return sum / static_cast< double >( band.size() );
}

DefensiveLineAlternatives
estimateDefensiveLineAlternatives( const WorldModel & wm,
                                   const Vector2D & carrier_pos )
{
    DefensiveLineAlternatives alt;
    std::vector< double > between_xs;
    std::vector< double > ahead_xs;

    for ( int unum = 1; unum <= 11; ++unum )
    {
        const AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 || ! opp->pos().isValid() )
        {
            continue;
        }
        const double opp_x = opp->pos().x;
        if ( opp_x > carrier_pos.x - 1.0 )
        {
            between_xs.push_back( opp_x );
            if ( opp_x > carrier_pos.x + 1.0 )
            {
                ahead_xs.push_back( opp_x );
            }
        }
    }

    alt.opponents_between_count = static_cast< int >( between_xs.size() );
    alt.opponents_ahead_count = static_cast< int >( ahead_xs.size() );

    if ( ! between_xs.empty() )
    {
        std::sort( between_xs.begin(), between_xs.end() );
        alt.line_backline_min_x = between_xs.front();
        alt.line_backline_max_x = between_xs.back();
        alt.line_backline_median_x = percentileFromSorted( between_xs, 0.50 );
        alt.line_percentile_25_x = percentileFromSorted( between_xs, 0.25 );
        alt.line_percentile_50_x = percentileFromSorted( between_xs, 0.50 );
        alt.line_percentile_75_x = percentileFromSorted( between_xs, 0.75 );
    }

    if ( ! ahead_xs.empty() )
    {
        std::sort( ahead_xs.begin(), ahead_xs.end() );
        alt.opponents_ahead_x_min = ahead_xs.front();
        alt.opponents_ahead_x_max = ahead_xs.back();
        alt.opponents_ahead_x_median = percentileFromSorted( ahead_xs, 0.50 );
        alt.line_nearest_ahead_x = ahead_xs.front();
        const std::size_t line_index
            = std::min( std::size_t( 3 ), ahead_xs.size() - 1 );
        alt.line_current_x = ahead_xs[line_index];

        std::vector< std::vector< double > > bands;
        std::vector< double > current_band;
        for ( std::vector< double >::const_iterator it = ahead_xs.begin();
              it != ahead_xs.end();
              ++it )
        {
            if ( current_band.empty() || *it - current_band.back() <= 8.0 )
            {
                current_band.push_back( *it );
            }
            else
            {
                bands.push_back( current_band );
                current_band.clear();
                current_band.push_back( *it );
            }
        }
        if ( ! current_band.empty() )
        {
            bands.push_back( current_band );
        }

        if ( ! bands.empty() )
        {
            alt.line_first_compact_band_x = bandRepresentativeX( bands[0] );
            if ( bands.size() >= 2 )
            {
                alt.line_second_compact_band_x = bandRepresentativeX( bands[1] );
            }
        }
    }

    return alt;
}

bool
passBreaksLineAtX( const Vector2D & target,
                   const double line_x )
{
    if ( ! target.isValid() || line_x <= -500.0 )
    {
        return false;
    }
    return target.x > line_x + 0.5;
}

CompactDefensiveLine
estimateCompactDefensiveLine( const WorldModel & wm,
                              const Vector2D & carrier_pos )
{
    CompactDefensiveLine info;
    std::vector< double > ahead_xs;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 || ! opp->pos().isValid() )
        {
            continue;
        }
        const Vector2D & pos = opp->pos();
        if ( pos.x > carrier_pos.x - 1.0 )
        {
            ++info.between_ball_and_goal;
            info.max_between_ball_and_goal_x = std::max( info.max_between_ball_and_goal_x,
                                                         pos.x );
            if ( pos.x > carrier_pos.x + 1.0 )
            {
                ahead_xs.push_back( pos.x );
            }
        }
    }

    if ( ! ahead_xs.empty() )
    {
        std::sort( ahead_xs.begin(), ahead_xs.end() );
        const std::size_t line_index = std::min( std::size_t( 3 ), ahead_xs.size() - 1 );
        info.line_x = ahead_xs[line_index];
        const double band_lo = info.line_x;
        const double band_hi = info.line_x + 8.0;
        for ( int unum = 1; unum <= 11; ++unum )
        {
            const AbstractPlayerObject * opp = wm.theirPlayer( unum );
            if ( ! opp || ! opp->pos().isValid() )
            {
                continue;
            }
            if ( opp->pos().x >= band_lo && opp->pos().x <= band_hi )
            {
                ++info.compact_band;
            }
        }
    }
    return info;
}

double
nearestOpponentDist( const WorldModel & wm, const Vector2D & point )
{
    double best = -1.0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const AbstractPlayerObject * opp = wm.theirPlayer( unum );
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
receiverOnsideForLineBreak( const WorldModel & wm, const Vector2D & pos )
{
    if ( ! ServerParam::i().useOffside() )
    {
        return true;
    }
    return pos.x < wm.offsideLineX() - 0.5;
}

bool
lineBreakPassLaneAllowed( const Vector2D & point,
                          const ChainActionSetting * setting )
{
    if ( ! point.isValid() || ! setting )
    {
        return false;
    }
    const double abs_y = std::fabs( point.y );
    if ( setting->mLineBreakPassPreferenceAllowCenter && abs_y < 10.0 )
    {
        return true;
    }
    if ( setting->mLineBreakPassPreferenceAllowHalfSpace
         && abs_y >= 10.0 && abs_y < 20.0 )
    {
        return true;
    }
    return false;
}

bool
passBreaksCompactLineV1( const Vector2D & target,
                         const Vector2D & carrier_pos,
                         const CompactDefensiveLine & line )
{
    if ( ! target.isValid() )
    {
        return false;
    }
    if ( target.x <= carrier_pos.x + 1.0 )
    {
        return false;
    }
    if ( line.line_x > -500.0 && target.x > line.line_x + 0.5 )
    {
        return true;
    }
    // Beyond opponents between ball and goal (proxy).
    if ( line.max_between_ball_and_goal_x > -500.0
         && target.x > line.max_between_ball_and_goal_x + 0.5 )
    {
        return true;
    }
    return false;
}

bool
passBreaksCompactLineV2( const Vector2D & target,
                         const Vector2D & carrier_pos,
                         const CompactDefensiveLine & line )
{
    if ( ! target.isValid() )
    {
        return false;
    }
    (void)carrier_pos;
    if ( line.line_x <= -500.0 )
    {
        return false;
    }
    return target.x > line.line_x + 0.5;
}

const char *
cooperativeCategoryLabel( const CooperativeAction::ActionCategory category )
{
    switch ( category )
    {
    case CooperativeAction::Pass:
        return "pass";
    case CooperativeAction::Dribble:
        return "dribble";
    case CooperativeAction::Shoot:
        return "shoot";
    case CooperativeAction::Hold:
        return "hold";
    default:
        return "other";
    }
}

bool
selectedActionNeedsLineBreakPreference( const CooperativeAction & action,
                                        const Vector2D & carrier_pos )
{
    const Vector2D & target = action.targetPoint();
    if ( ! target.isValid() )
    {
        return false;
    }

    if ( action.category() == CooperativeAction::Pass )
    {
        const double dx = target.x - carrier_pos.x;
        if ( dx < -1.0 )
        {
            return true;
        }
        if ( std::fabs( dx ) <= 1.0 )
        {
            return true;
        }
        if ( is_wing_lane( target ) )
        {
            return true;
        }
        return false;
    }

    if ( action.category() == CooperativeAction::Dribble )
    {
        return target.x <= carrier_pos.x + 1.0;
    }

    return false;
}

const char *
classifyPassDirectionDx( const double dx )
{
    if ( dx > 1.0 )
    {
        return "forward";
    }
    if ( dx < -1.0 )
    {
        return "backward";
    }
    return "lateral";
}

int
classifyProgressivePassTier( const bool safe_with_noise,
                             const int danger_eval,
                             const double target_x_gain,
                             const char * lane,
                             const double target_dist_to_goal,
                             const bool breaks_first_line )
{
    const bool tier1
        = safe_with_noise
        && danger_eval <= 0
        && target_x_gain > 3.0;
    const bool tier2
        = tier1
        && lane
        && ( std::strcmp( lane, "center" ) == 0
             || std::strcmp( lane, "half_space" ) == 0 );
    const bool tier3
        = tier2
        && target_dist_to_goal >= 0.0
        && target_dist_to_goal < 35.0;
    const bool tier4 = tier2 && breaks_first_line;
    if ( tier4 ) return 4;
    if ( tier3 ) return 3;
    if ( tier2 ) return 2;
    if ( tier1 ) return 1;
    return 0;
}

const char *
classifyProgressiveRisk( const bool safe_with_noise,
                         const int normalized_intercept_margin,
                         const int danger_eval,
                         const double cand_mark_dist,
                         const double selected_mark_dist )
{
    const bool marked_too_much
        = cand_mark_dist >= 0.0 && cand_mark_dist < 2.5;
    if ( safe_with_noise
         && normalized_intercept_margin >= 2
         && danger_eval <= 0
         && ( selected_mark_dist < 0.0 || cand_mark_dist >= selected_mark_dist - 1.0 ) )
    {
        return "low";
    }
    if ( safe_with_noise
         && normalized_intercept_margin >= 1
         && danger_eval <= 0
         && ! marked_too_much )
    {
        return "medium";
    }
    return "high";
}

struct LineBreakPassCandidateDiag {
    bool is_pass = false;
    bool forward_enough = false;
    bool center_or_half = false;
    bool breaks_line_v1 = false;
    bool breaks_line_v2 = false;
    bool breaks_current_line = false;
    bool breaks_first_line = false;
    bool breaks_second_line = false;
    bool breaks_backline = false;
    bool safe = false;
    bool safe_with_noise = false;
    const char * safe_with_noise_reason = "";
    bool safe_without_noise = false;
    bool intercept_ok = false;
    bool congestion_ok = false;
    bool within_margin = false;
    bool fully_eligible = false;
    bool offside = true;
    double evaluation = -1.0e10;
    double target_x_gain = 0.0;
    double receiver_mark_dist = -1.0;
    double pass_distance = -1.0;
    double first_speed = -1.0;
    double ball_speed_max = -1.0;
    double pass_angle = -181.0;
    double target_nearest_opp_dist = -1.0;
    int opponent_count_near_path = 0;
    int opponent_count_near_receiver = 0;
    int intercept_cycle_diff = 0;
    int receiver_reach_cycle = 0;
    int ball_travel_cycle = 0;
    int opponent_reach_cycle = 0;
    bool opp_can_intercept_before_kick = false;
    bool opp_can_intercept_before_kick_maybe = false;
    int nearest_opponent_unum_to_path = 0;
    Vector2D nearest_opponent_pos = Vector2D::INVALIDATED;
    double opponent_to_path_min_dist = -1.0;
    double opponent_to_target_dist = -1.0;
    double opponent_to_receiver_dist = -1.0;
    const char * intercept_reason = "";
    int receiver_pos_count = 0;
    int opponent_pos_count = 0;
    int danger_eval = 0;
    int receiver_unum = 0;
    const char * pass_type = "";
    Vector2D passer_pos = Vector2D::INVALIDATED;
    Vector2D ball_start_pos = Vector2D::INVALIDATED;
    Vector2D target = Vector2D::INVALIDATED;
    Vector2D receiver_pos = Vector2D::INVALIDATED;
    const char * lane = "";
    int generator_ball_move_step = -1;
    int generator_receiver_step = -1;
    int generator_opponent_step = -1;
    int generator_kick_count = -1;
    int generator_o_step = -1;
    int generator_self_step = -1;
    int generator_tm_step = -1;
    int generator_opp_step = -1;
    int generator_opp_minus_receiver_step = 0;
    int generator_opp_minus_ball_step = 0;
    int generator_opp_minus_kick_count = 0;
    int generator_blocking_opponent_unum = 0;
    Vector2D generator_blocking_opponent_pos = Vector2D::INVALIDATED;
    Vector2D generator_receiver_pos = Vector2D::INVALIDATED;
    Vector2D generator_ball_pos = Vector2D::INVALIDATED;
    double defensive_line_x = -1000.0;
    double target_x_minus_current_line = -1000.0;
    double target_x_minus_first_line = -1000.0;
    double target_x_minus_backline = -1000.0;
    int opponents_between_ball_and_goal = 0;
    int compact_line_count = 0;
    std::vector< std::string > rejection_reasons_v1;
    std::vector< std::string > rejection_reasons_v2;
};

int
countOpponentsNearPoint( const WorldModel & wm,
                         const Vector2D & point,
                         const double radius )
{
    int n = 0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || ! opp->pos().isValid() )
        {
            continue;
        }
        if ( opp->pos().dist( point ) <= radius )
        {
            ++n;
        }
    }
    return n;
}

int
countOpponentsNearSegment( const WorldModel & wm,
                           const Vector2D & from,
                           const Vector2D & to,
                           const double radius )
{
    int n = 0;
    const Segment2D seg( from, to );
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || ! opp->pos().isValid() )
        {
            continue;
        }
        if ( seg.dist( opp->pos() ) <= radius )
        {
            ++n;
        }
    }
    return n;
}

void
nearestOpponentToPath( const WorldModel & wm,
                       const Segment2D & seg,
                       int * unum,
                       Vector2D * pos,
                       double * min_dist )
{
    if ( unum ) *unum = 0;
    if ( pos ) *pos = Vector2D::INVALIDATED;
    if ( min_dist ) *min_dist = -1.0;
    for ( int i = 1; i <= 11; ++i )
    {
        const AbstractPlayerObject * opp = wm.theirPlayer( i );
        if ( ! opp || ! opp->pos().isValid() )
        {
            continue;
        }
        const double d = seg.dist( opp->pos() );
        if ( ! min_dist || *min_dist < 0.0 || d < *min_dist )
        {
            if ( min_dist ) *min_dist = d;
            if ( unum ) *unum = i;
            if ( pos ) *pos = opp->pos();
        }
    }
}

void
diagnoseLineBreakPassCandidate(
    const WorldModel & wm,
    const Vector2D & carrier_pos,
    const CompactDefensiveLine & line,
    const DefensiveLineAlternatives & alt,
    const ChainActionSetting * setting,
    const double min_score,
    const ActionChainFirstStepCandidate & candidate_row,
    LineBreakPassCandidateDiag * diag )
{
    if ( ! diag || ! setting )
    {
        return;
    }

    *diag = LineBreakPassCandidateDiag();
    const CooperativeAction & candidate = candidate_row.pair.action();
    diag->evaluation = candidate_row.evaluation;
    diag->danger_eval = candidate.danger();

    if ( candidate.category() != CooperativeAction::Pass )
    {
        diag->rejection_reasons_v1.push_back( "not_pass" );
        diag->rejection_reasons_v2.push_back( "not_pass" );
        return;
    }
    diag->is_pass = true;

    const Vector2D & target_point = candidate.targetPoint();
    if ( ! target_point.isValid() )
    {
        diag->rejection_reasons_v1.push_back( "invalid_target" );
        diag->rejection_reasons_v2.push_back( "invalid_target" );
        return;
    }

    diag->target = target_point;
    diag->receiver_unum = candidate.targetPlayerUnum();
    diag->pass_type = candidate.description();
    diag->passer_pos = carrier_pos;
    diag->ball_start_pos = wm.ball().pos();
    diag->receiver_pos = target_point;
    if ( candidate.targetPlayerUnum() > 0 )
    {
        const AbstractPlayerObject * tm
            = wm.ourPlayer( candidate.targetPlayerUnum() );
        if ( tm && tm->pos().isValid() )
        {
            diag->receiver_pos = tm->pos();
        }
    }

    diag->lane = gameAnalysisAttackLaneFromPos( diag->receiver_pos );
    diag->target_x_gain = diag->receiver_pos.x - carrier_pos.x;
    diag->offside = receiverOnsideForLineBreak( wm, diag->receiver_pos );
    diag->receiver_mark_dist = nearestOpponentDist( wm, diag->receiver_pos );
    diag->target_nearest_opp_dist = diag->receiver_mark_dist;
    diag->pass_distance = carrier_pos.dist( diag->receiver_pos );
    diag->first_speed = candidate.firstBallSpeed();
    diag->ball_speed_max = ServerParam::i().ballSpeedMax();
    diag->pass_angle = ( diag->receiver_pos - carrier_pos ).th().degree();
    diag->opponent_count_near_receiver
        = countOpponentsNearPoint( wm, diag->receiver_pos, 5.0 );
    diag->opponent_count_near_path
        = countOpponentsNearSegment( wm, carrier_pos, diag->receiver_pos, 2.0 );
    diag->safe = is_safe_first_step_candidate( candidate_row.pair )
        && candidate.danger() <= 0;
    diag->safe_with_noise = candidate.safeWithNoise();
    diag->safe_with_noise_reason = candidate.safeWithNoiseReason();
    diag->safe_without_noise = candidate.danger() <= 0;
    const int self_step = wm.interceptTable().selfStep();
    const int opp_step = wm.interceptTable().opponentStep();
    diag->receiver_reach_cycle = candidate.M_tm_min_dif_cycle;
    diag->ball_travel_cycle = candidate.durationStep();
    diag->opponent_reach_cycle = candidate.M_opp_min_dif_cycle;
    diag->generator_ball_move_step = candidate.M_generator_ball_move_step;
    diag->generator_receiver_step = candidate.M_generator_receiver_step;
    diag->generator_opponent_step = candidate.M_generator_opponent_step;
    diag->generator_kick_count = candidate.M_generator_kick_count;
    diag->generator_o_step = candidate.M_generator_o_step;
    diag->generator_self_step = candidate.M_generator_self_step;
    diag->generator_tm_step = candidate.M_generator_tm_step;
    diag->generator_opp_step = candidate.M_generator_opp_step;
    diag->generator_opp_minus_receiver_step = candidate.M_generator_opp_minus_receiver_step;
    diag->generator_opp_minus_ball_step = candidate.M_generator_opp_minus_ball_step;
    diag->generator_opp_minus_kick_count = candidate.M_generator_opp_minus_kick_count;
    diag->generator_blocking_opponent_unum = candidate.M_generator_blocking_opponent_unum;
    diag->generator_blocking_opponent_pos = candidate.M_generator_blocking_opponent_pos;
    diag->generator_receiver_pos = candidate.M_generator_receiver_pos;
    diag->generator_ball_pos = candidate.M_generator_ball_pos;
    if ( diag->receiver_reach_cycle <= 0 )
    {
        diag->receiver_reach_cycle = self_step;
    }
    if ( diag->opponent_reach_cycle <= 0 )
    {
        diag->opponent_reach_cycle = opp_step;
    }
    diag->intercept_cycle_diff
        = diag->opponent_reach_cycle - diag->receiver_reach_cycle;
    const int kick_step = candidate.kickCount();
    if ( opp_step < kick_step )
    {
        diag->opp_can_intercept_before_kick = true;
    }
    else if ( opp_step <= kick_step )
    {
        diag->opp_can_intercept_before_kick_maybe = true;
    }
    diag->intercept_ok = candidate.safeWithNoise();
    diag->congestion_ok = diag->opponent_count_near_receiver <= 2
        && diag->opponent_count_near_path <= 2;
    const Segment2D seg( carrier_pos, diag->receiver_pos );
    nearestOpponentToPath( wm,
                           seg,
                           &diag->nearest_opponent_unum_to_path,
                           &diag->nearest_opponent_pos,
                           &diag->opponent_to_path_min_dist );
    if ( diag->nearest_opponent_pos.isValid() )
    {
        diag->opponent_to_target_dist
            = diag->nearest_opponent_pos.dist( diag->receiver_pos );
        diag->opponent_to_receiver_dist = diag->opponent_to_target_dist;
    }
    diag->receiver_pos_count = wm.ourPlayer( diag->receiver_unum )
        ? wm.ourPlayer( diag->receiver_unum )->posCount()
        : -1;
    diag->opponent_pos_count = diag->nearest_opponent_unum_to_path > 0
        && wm.theirPlayer( diag->nearest_opponent_unum_to_path )
        ? wm.theirPlayer( diag->nearest_opponent_unum_to_path )->posCount()
        : -1;
    if ( diag->receiver_reach_cycle < 0 )
    {
        diag->intercept_reason = "receiver_uncertain";
    }
    else if ( diag->opponent_reach_cycle < 0 )
    {
        diag->intercept_reason = "opponent_uncertain";
    }
    else if ( diag->intercept_cycle_diff < 0 )
    {
        diag->intercept_reason = "opponent_reaches_before_receiver";
    }
    else if ( diag->intercept_cycle_diff == 0 )
    {
        diag->intercept_reason = "opponent_same_cycle";
    }
    else if ( diag->intercept_cycle_diff == -1 )
    {
        diag->intercept_reason = "opponent_beats_by_1";
    }
    else if ( diag->intercept_cycle_diff <= -2 )
    {
        diag->intercept_reason = "opponent_beats_by_2plus";
    }
    else if ( diag->safe_without_noise && ! diag->safe_with_noise )
    {
        diag->intercept_reason = "safe_without_noise_but_noise_blocks";
    }
    else if ( ! diag->congestion_ok )
    {
        diag->intercept_reason = "path_congestion";
    }
    else if ( ! diag->safe_with_noise && diag->safe_without_noise )
    {
        diag->intercept_reason = "safe_without_noise_but_noise_blocks";
    }
    else
    {
        diag->intercept_reason = "unknown";
    }
    diag->defensive_line_x = line.line_x;
    diag->opponents_between_ball_and_goal = line.between_ball_and_goal;
    diag->compact_line_count = line.compact_band;
    diag->forward_enough
        = diag->target_x_gain >= setting->mLineBreakPassPreferenceMinTargetXGain;
    diag->center_or_half
        = lineBreakPassLaneAllowed( diag->receiver_pos, setting );
    diag->breaks_line_v1
        = passBreaksCompactLineV1( diag->receiver_pos, carrier_pos, line );
    diag->breaks_line_v2
        = passBreaksCompactLineV2( diag->receiver_pos, carrier_pos, line );
    diag->breaks_current_line
        = passBreaksLineAtX( diag->receiver_pos, alt.line_current_x );
    diag->breaks_first_line
        = passBreaksLineAtX( diag->receiver_pos, alt.line_first_compact_band_x );
    diag->breaks_second_line
        = passBreaksLineAtX( diag->receiver_pos, alt.line_second_compact_band_x );
    diag->breaks_backline
        = passBreaksLineAtX( diag->receiver_pos, alt.line_backline_max_x );
    if ( alt.line_current_x > -500.0 )
    {
        diag->target_x_minus_current_line
            = diag->receiver_pos.x - alt.line_current_x;
    }
    if ( alt.line_first_compact_band_x > -500.0 )
    {
        diag->target_x_minus_first_line
            = diag->receiver_pos.x - alt.line_first_compact_band_x;
    }
    if ( alt.line_backline_max_x > -500.0 )
    {
        diag->target_x_minus_backline
            = diag->receiver_pos.x - alt.line_backline_max_x;
    }
    diag->within_margin = candidate_row.evaluation + 1.0e-6 >= min_score;

    const bool marked_too_close
        = diag->receiver_mark_dist >= 0.0
        && diag->receiver_mark_dist
               < setting->mLineBreakPassPreferenceMaxReceiverMarkDist;
    const bool unsafe_candidate = ( ! candidate.safeWithNoise() ) || ( ! diag->safe );

    if ( ! diag->forward_enough )
    {
        diag->rejection_reasons_v1.push_back( "not_forward_enough" );
        diag->rejection_reasons_v2.push_back( "not_forward_enough" );
    }
    if ( ! diag->center_or_half )
    {
        diag->rejection_reasons_v1.push_back( "not_center_or_half_space" );
        diag->rejection_reasons_v2.push_back( "not_center_or_half_space" );
    }
    if ( ! diag->breaks_line_v1 )
    {
        diag->rejection_reasons_v1.push_back( "does_not_break_line" );
    }
    if ( ! diag->breaks_line_v2 )
    {
        diag->rejection_reasons_v2.push_back( "does_not_break_line" );
    }
    if ( marked_too_close )
    {
        diag->rejection_reasons_v1.push_back( "receiver_too_marked" );
        diag->rejection_reasons_v2.push_back( "receiver_too_marked" );
    }
    if ( candidate.danger() > 0 )
    {
        diag->rejection_reasons_v1.push_back( "danger_too_high" );
        diag->rejection_reasons_v2.push_back( "danger_too_high" );
    }
    if ( unsafe_candidate )
    {
        diag->rejection_reasons_v1.push_back( "unsafe_candidate" );
        diag->rejection_reasons_v2.push_back( "unsafe_candidate" );
    }
    if ( ! diag->within_margin )
    {
        diag->rejection_reasons_v1.push_back( "score_gap_too_large" );
        diag->rejection_reasons_v2.push_back( "score_gap_too_large" );
    }
    if ( ! diag->offside )
    {
        diag->rejection_reasons_v1.push_back( "offside" );
        diag->rejection_reasons_v2.push_back( "offside" );
    }

    diag->fully_eligible = diag->rejection_reasons_v1.empty();
}

int
lineBreakNearMissRank( const LineBreakPassCandidateDiag & diag )
{
    int rank = 0;
    if ( diag.forward_enough ) { ++rank; }
    if ( diag.center_or_half ) { ++rank; }
    if ( diag.breaks_line_v2 ) { ++rank; }
    if ( diag.safe ) { ++rank; }
    if ( diag.within_margin ) { ++rank; }
    if ( diag.offside ) { ++rank; }
    return rank;
}

void
updateLineNearMiss(
    GameAnalysisDecisionLog::LineBreakPassPreferenceLineNearMiss * near_miss,
    const LineBreakPassCandidateDiag & diag,
    const double reference_line_x,
    const double selected_eval )
{
    if ( ! near_miss || ! diag.is_pass || reference_line_x <= -500.0 )
    {
        return;
    }

    const double target_x_minus_line = diag.receiver_pos.x - reference_line_x;
    if ( target_x_minus_line > 0.5 )
    {
        return;
    }

    if ( ! near_miss->valid
         || target_x_minus_line > near_miss->target_x_minus_line )
    {
        near_miss->valid = true;
        near_miss->receiver_unum = diag.receiver_unum;
        near_miss->target = diag.target;
        near_miss->lane = diag.lane;
        near_miss->score = diag.evaluation;
        near_miss->selected_score = selected_eval;
        near_miss->score_gap_to_selected = diag.evaluation - selected_eval;
        near_miss->target_x_gain = diag.target_x_gain;
        near_miss->reference_line_x = reference_line_x;
        near_miss->target_x_minus_line = target_x_minus_line;
        near_miss->target_x = diag.receiver_pos.x;
        near_miss->receiver_mark_dist = diag.receiver_mark_dist;
        near_miss->danger_eval = diag.danger_eval;
        near_miss->safe_candidate = diag.safe;
    }
}

void
apply_progressive_pass_tier_bonus(
    const WorldModel & wm,
    std::vector< ActionStatePair > & chain,
    std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
    const ChainActionSetting * setting,
    double * selected_score,
    GameAnalysisDecisionLog::LineBreakPassPreferenceRecord * rec )
{
    if ( ! rec || ! setting )
    {
        return;
    }
    rec->progressive_pass_tier_bonus_enabled = setting->mUseProgressivePassTierBonus;
    rec->progressive_pass_tier_bonus_applied = false;
    if ( ! setting->mUseProgressivePassTierBonus
         || chain.empty()
         || wm.gameMode().type() != GameMode::PlayOn
         || wm.gameMode().isPenaltyKickMode() )
    {
        return;
    }
    const Vector2D carrier_pos = wm.self().pos();
    if ( ! carrier_pos.isValid() )
    {
        return;
    }
    auto dist_to_goal = []( const Vector2D & p )
    {
        if ( ! p.isValid() ) return -1.0;
        return p.dist( Vector2D( ServerParam::i().pitchHalfLength(), 0.0 ) );
    };
    const CooperativeAction & selected = chain.front().action();
    const double selected_eval
        = first_step_candidate_score_or( first_step_candidates,
                                         selected,
                                         ( selected_score ? *selected_score : -1.0e10 ) );
    const CompactDefensiveLine line = estimateCompactDefensiveLine( wm, carrier_pos );
    const DefensiveLineAlternatives alt
        = estimateDefensiveLineAlternatives( wm, carrier_pos );
    const double selected_goal_dist = dist_to_goal( selected.targetPoint() );
    const double selected_mark_dist
        = selected.targetPoint().isValid()
        ? nearestOpponentDist( wm, selected.targetPoint() )
        : -1.0;
    const int selected_tier = classifyProgressivePassTier(
        selected.safeWithNoise(),
        selected.danger(),
        selected.targetPoint().isValid() ? selected.targetPoint().x - carrier_pos.x : -1.0e10,
        gameAnalysisAttackLaneFromPos( selected.targetPoint() ),
        selected_goal_dist,
        passBreaksLineAtX( selected.targetPoint(), alt.line_first_compact_band_x ) );
    rec->selected_tier_before_bonus = selected_tier;
    rec->selected_pass_tier = selected_tier;
    rec->selected_action_before_bonus = cooperativeCategoryLabel( selected.category() );
    rec->selected_score_before_bonus = selected_eval;
    rec->original_selected_receiver = selected.targetPlayerUnum();
    rec->original_selected_tier = selected_tier;
    rec->original_selected_score = selected_eval;
    rec->final_selected_receiver = rec->original_selected_receiver;
    rec->final_selected_tier = selected_tier;
    rec->final_selected_score = selected_eval;
    if ( setting->mProgressivePassBonusApplyOnlyWhenSelectedTierLow
         && selected_tier > 1 )
    {
        rec->final_selected_after_bonus = rec->selected_action_before_bonus;
        return;
    }

    const double min_score = selected_eval - setting->mProgressivePassBonusMaxScoreGap;
    double best_bonus_after = -1.0e10;
    double best_bonus_before = -1.0e10;
    int best_bonus_receiver = 0;
    int best_bonus_tier = 0;
    const char * best_bonus_risk = "";
    int best_bonus_intercept_margin = 0;
    double best_bonus_target_x_gain = -1.0e10;
    double best_bonus_target_dist_to_goal = -1.0;
    std::vector< ActionChainFirstStepCandidate >::iterator best_bonus_it
        = first_step_candidates.end();
    for ( std::vector< ActionChainFirstStepCandidate >::iterator it = first_step_candidates.begin();
          it != first_step_candidates.end();
          ++it )
    {
        if ( it->pair.action().category() != CooperativeAction::Pass )
        {
            continue;
        }
        LineBreakPassCandidateDiag diag;
        diagnoseLineBreakPassCandidate( wm,
                                        carrier_pos,
                                        line,
                                        alt,
                                        setting,
                                        min_score,
                                        *it,
                                        &diag );
        if ( ! diag.is_pass || ! diag.offside )
        {
            continue;
        }
        const bool mark_ok
            = diag.receiver_mark_dist < 0.0
            || diag.receiver_mark_dist >= setting->mLineBreakPassPreferenceMaxReceiverMarkDist;
        if ( ! mark_ok
             || ! diag.safe_with_noise
             || diag.danger_eval > 0
             || diag.generator_opp_minus_ball_step < setting->mProgressivePassBonusMinInterceptMargin
             || it->evaluation + 1.0e-6 < selected_eval - setting->mProgressivePassBonusMaxScoreGap )
        {
            continue;
        }
        const double cand_goal_dist = dist_to_goal( diag.target );
        const int cand_tier = classifyProgressivePassTier( diag.safe_with_noise,
                                                           diag.danger_eval,
                                                           diag.target_x_gain,
                                                           diag.lane,
                                                           cand_goal_dist,
                                                           diag.breaks_first_line );
        if ( cand_tier != 2 && cand_tier != 3 )
        {
            continue;
        }
        const char * risk
            = classifyProgressiveRisk( diag.safe_with_noise,
                                       diag.generator_opp_minus_ball_step,
                                       diag.danger_eval,
                                       diag.receiver_mark_dist,
                                       selected_mark_dist );
        if ( std::strcmp( risk, "high" ) == 0
             && ! setting->mProgressivePassBonusAllowHighRisk )
        {
            continue;
        }
        if ( std::strcmp( risk, "medium" ) == 0
             && ! setting->mProgressivePassBonusAllowMediumRisk )
        {
            continue;
        }
        const double bonus
            = ( cand_tier == 2
                ? setting->mProgressivePassTier2Bonus
                : setting->mProgressivePassTier3Bonus );
        if ( bonus == 0.0 )
        {
            continue;
        }
        const double before = it->evaluation;
        it->evaluation += bonus;
        if ( it->evaluation > best_bonus_after )
        {
            best_bonus_before = before;
            best_bonus_after = it->evaluation;
            best_bonus_receiver = diag.receiver_unum;
            best_bonus_tier = cand_tier;
            best_bonus_risk = risk;
            best_bonus_intercept_margin = diag.generator_opp_minus_ball_step;
            best_bonus_target_x_gain = diag.target_x_gain;
            best_bonus_target_dist_to_goal = cand_goal_dist;
            best_bonus_it = it;
        }
        rec->progressive_pass_tier_bonus_applied = true;
        rec->progressive_bonus_candidate_receiver = diag.receiver_unum;
        rec->progressive_bonus_candidate_tier = cand_tier;
        rec->progressive_bonus_candidate_score_before = before;
        rec->progressive_bonus_candidate_score_after = it->evaluation;
        rec->progressive_bonus_value = bonus;
        rec->progressive_bonus_risk_class = risk;
        rec->progressive_bonus_normalized_intercept_margin
            = diag.generator_opp_minus_ball_step;
        rec->progressive_bonus_receiver_mark_dist = diag.receiver_mark_dist;
        rec->progressive_bonus_target_x_gain = diag.target_x_gain;
        rec->progressive_bonus_target_dist_to_goal = cand_goal_dist;
    }
    if ( best_bonus_it != first_step_candidates.end() )
    {
        rec->final_selected_after_bonus = rec->selected_action_before_bonus;
        rec->winning_bonus_receiver = best_bonus_receiver;
        rec->winning_bonus_tier = best_bonus_tier;
        rec->winning_bonus_score_before = best_bonus_before;
        rec->winning_bonus_score_after = best_bonus_after;
        rec->winning_bonus_score_gap_before = best_bonus_before - selected_eval;
        rec->winning_bonus_score_gap_after = best_bonus_after - selected_eval;
        rec->winning_bonus_risk_class = best_bonus_risk;
        rec->winning_bonus_normalized_intercept_margin = best_bonus_intercept_margin;
        rec->winning_bonus_target_x_gain = best_bonus_target_x_gain;
        rec->winning_bonus_target_dist_to_goal = best_bonus_target_dist_to_goal;
        const int changed_to_tier = classifyProgressivePassTier(
            best_bonus_it->pair.action().safeWithNoise(),
            best_bonus_it->pair.action().danger(),
            best_bonus_it->pair.action().targetPoint().isValid()
                ? best_bonus_it->pair.action().targetPoint().x - carrier_pos.x
                : -1.0e10,
            gameAnalysisAttackLaneFromPos( best_bonus_it->pair.action().targetPoint() ),
            dist_to_goal( best_bonus_it->pair.action().targetPoint() ),
            passBreaksLineAtX( best_bonus_it->pair.action().targetPoint(),
                               alt.line_first_compact_band_x ) );
        rec->changed_from_tier = selected_tier;
        rec->changed_to_tier = changed_to_tier;
        const bool same_receiver
            = selected.targetPlayerUnum()
              == best_bonus_it->pair.action().targetPlayerUnum();
        const bool same_category
            = selected.category() == best_bonus_it->pair.action().category();
        const bool same_target
            = selected.targetPoint().isValid()
              && best_bonus_it->pair.action().targetPoint().isValid()
              && selected.targetPoint().dist(
                     best_bonus_it->pair.action().targetPoint() ) <= 0.2;
        const bool same_receiver_same_target
            = same_receiver && same_category && same_target;
        const bool real_selection_change = ! same_receiver_same_target;
        rec->same_receiver_same_target = same_receiver_same_target;
        rec->real_selection_change = false;
        rec->same_target_reclassified = false;
        if ( real_selection_change
             && best_bonus_after > selected_eval + 1.0e-6 )
        {
            chain.front() = best_bonus_it->pair;
            rec->bonus_changed_selection = true;
            rec->winning_bonus_changed_selection = true;
            rec->real_selection_change = true;
            rec->final_selected_after_bonus
                = cooperativeCategoryLabel( best_bonus_it->pair.action().category() );
            rec->final_selected_receiver = best_bonus_it->pair.action().targetPlayerUnum();
            rec->final_selected_tier = changed_to_tier;
            rec->final_selected_score = best_bonus_it->evaluation;
            if ( selected_score ) *selected_score = best_bonus_it->evaluation;
        }
        else
        {
            rec->winning_bonus_changed_selection = false;
            rec->final_selected_receiver = rec->original_selected_receiver;
            rec->final_selected_tier = selected_tier;
            rec->final_selected_score = selected_eval;
            if ( same_receiver_same_target && changed_to_tier != selected_tier )
            {
                rec->same_target_reclassified = true;
            }
        }
    }
    else
    {
        rec->final_selected_after_bonus = rec->selected_action_before_bonus;
    }
}

void
apply_line_break_pass_preference(
    const WorldModel & wm,
    std::vector< ActionStatePair > & chain,
    const std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
    const ChainActionSetting * setting,
    double * selected_score,
    GameAnalysisDecisionLog::LineBreakPassPreferenceRecord * rec )
{
    if ( ! rec )
    {
        return;
    }

    *rec = GameAnalysisDecisionLog::LineBreakPassPreferenceRecord();
    const bool diagnostic_active
        = setting
        && ( setting->mUseLineBreakPassPreference
             || setting->mLineBreakPassPreferenceDryRun );
    rec->line_break_pass_preference_enabled
        = ( setting && setting->mUseLineBreakPassPreference );
    rec->line_break_pass_preference_dry_run
        = ( setting && setting->mLineBreakPassPreferenceDryRun );

    if ( ! diagnostic_active || chain.empty() )
    {
        rec->skip_reason = "disabled";
        return;
    }

    if ( wm.gameMode().type() != GameMode::PlayOn
         || wm.gameMode().isPenaltyKickMode() )
    {
        rec->skip_reason = "set_play_or_penalty";
        return;
    }

    const Vector2D carrier_pos = wm.self().pos();
    if ( ! carrier_pos.isValid() )
    {
        rec->skip_reason = "invalid_carrier";
        return;
    }

    rec->carrier_pos = carrier_pos;
    rec->carrier_x = carrier_pos.x;
    rec->ball_x = wm.ball().pos().isValid() ? wm.ball().pos().x : carrier_pos.x;
    rec->carrier_lane = gameAnalysisAttackLaneFromPos( carrier_pos );

    const CooperativeAction & selected = chain.front().action();
    const ActionChainFirstStepCandidate * selected_row
        = find_first_step_candidate_for_action( first_step_candidates, selected );
    const double selected_eval
        = first_step_candidate_score_or( first_step_candidates,
                                         selected,
                                         ( selected_score ? *selected_score
                                                           : -1.0e10 ) );

    rec->selected_action = cooperativeCategoryLabel( selected.category() );
    rec->selected_target = selected.targetPoint();
    rec->selected_receiver = selected.targetPlayerUnum();
    rec->selected_pass_type = selected.description();
    rec->selected_lane = gameAnalysisAttackLaneFromPos( rec->selected_target );
    rec->selected_score = selected_eval;
    rec->selected_base_field_score
        = selected_row ? selected_row->score_before_centrality : -1.0e10;
    rec->selected_danger_eval = selected.danger();
    rec->selected_spend_time = selected.durationStep();
    rec->selected_safe_with_noise = selected.safeWithNoise();
    rec->selected_normalized_intercept_margin = selected.M_generator_opp_minus_ball_step;
    if ( rec->selected_target.isValid() )
    {
        rec->selected_target_x = rec->selected_target.x;
        rec->selected_direction
            = classifyPassDirectionDx( rec->selected_target.x - carrier_pos.x );
    }

    rec->original_action = rec->selected_action;
    rec->original_target = rec->selected_target;
    rec->original_receiver = rec->selected_receiver;
    rec->original_lane = rec->selected_lane;
    rec->original_score = selected_eval;

    const CompactDefensiveLine line = estimateCompactDefensiveLine( wm, carrier_pos );
    const DefensiveLineAlternatives alt
        = estimateDefensiveLineAlternatives( wm, carrier_pos );
    rec->defensive_line_x = line.line_x;
    rec->line_current_x = alt.line_current_x;
    rec->line_nearest_ahead_x = alt.line_nearest_ahead_x;
    rec->line_first_compact_band_x = alt.line_first_compact_band_x;
    rec->line_second_compact_band_x = alt.line_second_compact_band_x;
    rec->line_backline_min_x = alt.line_backline_min_x;
    rec->line_backline_median_x = alt.line_backline_median_x;
    rec->line_backline_max_x = alt.line_backline_max_x;
    rec->line_percentile_25_x = alt.line_percentile_25_x;
    rec->line_percentile_50_x = alt.line_percentile_50_x;
    rec->line_percentile_75_x = alt.line_percentile_75_x;
    rec->opponents_ahead_count = alt.opponents_ahead_count;
    rec->opponents_ahead_x_min = alt.opponents_ahead_x_min;
    rec->opponents_ahead_x_median = alt.opponents_ahead_x_median;
    rec->opponents_ahead_x_max = alt.opponents_ahead_x_max;
    rec->max_opponent_x_between_ball_and_goal = line.max_between_ball_and_goal_x;
    rec->compact_line_count = line.compact_band;
    rec->opponents_between_ball_and_goal = line.between_ball_and_goal;
    const double min_score
        = selected_eval - setting->mLineBreakPassPreferenceScoreMargin;

    const ActionChainFirstStepCandidate * best_replacement_v1 = 0;
    const ActionChainFirstStepCandidate * best_replacement_v2 = 0;
    const ActionChainFirstStepCandidate * best_first_line_candidate = 0;
    const ActionChainFirstStepCandidate * best_safe_first_line_candidate = 0;
    LineBreakPassCandidateDiag best_first_line_diag;
    LineBreakPassCandidateDiag best_safe_first_line_diag;
    double best_target_x_gain_v1 = 0.0;
    bool best_breaks_line_v1 = false;
    double best_receiver_mark_dist_v1 = -1.0;
    bool has_firstline_m5_gain5_a = false;
    bool has_firstline_m8_gain5_a = false;
    bool has_firstline_m10_gain5_a = false;
    bool has_firstline_m5_gain3_a = false;
    bool has_firstline_m8_gain3_a = false;
    bool has_firstline_m10_gain3_a = false;
    bool has_firstline_m5_gain5_b = false;
    bool has_firstline_m8_gain5_b = false;
    bool has_firstline_m10_gain5_b = false;
    bool has_firstline_m5_gain3_b = false;
    bool has_firstline_m8_gain3_b = false;
    bool has_firstline_m10_gain3_b = false;
    bool has_generator_trusted_candidate_margin5 = false;
    const ActionChainFirstStepCandidate * best_generator_trusted_candidate_margin5 = 0;
    const ActionChainFirstStepCandidate * best_upgrade_margin3 = 0;
    const ActionChainFirstStepCandidate * best_upgrade_margin5 = 0;
    const ActionChainFirstStepCandidate * best_upgrade_margin8 = 0;
    LineBreakPassCandidateDiag best_upgrade_diag_margin3;
    LineBreakPassCandidateDiag best_upgrade_diag_margin5;
    LineBreakPassCandidateDiag best_upgrade_diag_margin8;
    const ActionChainFirstStepCandidate * ladder_best_tier1 = 0;
    const ActionChainFirstStepCandidate * ladder_best_tier2 = 0;
    const ActionChainFirstStepCandidate * ladder_best_tier3 = 0;
    const ActionChainFirstStepCandidate * ladder_best_tier4 = 0;
    LineBreakPassCandidateDiag ladder_best_tier1_diag;
    LineBreakPassCandidateDiag ladder_best_tier2_diag;
    LineBreakPassCandidateDiag ladder_best_tier3_diag;
    LineBreakPassCandidateDiag ladder_best_tier4_diag;

    int near_miss_rank = -1;
    double near_miss_score = -1.0e10;

    const auto updateMax = []( double value, double * slot )
    {
        if ( ! slot ) return;
        if ( *slot < -1.0e9 || value > *slot )
        {
            *slot = value;
        }
    };

    const bool selected_breaks_first_line
        = passBreaksLineAtX( rec->selected_target, alt.line_first_compact_band_x );
    const bool selected_is_backward
        = std::strcmp( rec->selected_direction, "backward" ) == 0;
    const bool selected_is_lateral
        = std::strcmp( rec->selected_direction, "lateral" ) == 0;
    const bool selected_is_wing
        = std::strcmp( rec->selected_lane, "wing" ) == 0;
    const bool selected_is_pass
        = selected.category() == CooperativeAction::Pass;
    const bool selected_is_progressive
        = rec->selected_target.isValid()
        && rec->selected_target.x > carrier_pos.x + 1.0
        && ! selected_is_wing;
    rec->selected_is_backward = selected_is_backward;
    rec->selected_is_lateral = selected_is_lateral;
    rec->selected_is_wing = selected_is_wing;
    rec->selected_is_progressive = selected_is_progressive;
    rec->selected_is_already_line_break = selected_breaks_first_line;
    rec->selected_pass_target_x_gain
        = rec->selected_target.isValid()
        ? ( rec->selected_target.x - carrier_pos.x )
        : -1.0e10;
    rec->selected_breaks_first_line = selected_breaks_first_line;
    auto dist_to_goal = []( const Vector2D & p )
    {
        if ( ! p.isValid() ) return -1.0;
        const Vector2D goal( ServerParam::i().pitchHalfLength(), 0.0 );
        return p.dist( goal );
    };
    rec->selected_target_dist_to_goal = dist_to_goal( rec->selected_target );
    rec->selected_receiver_dist_to_goal = dist_to_goal( rec->selected_target );
    rec->selected_receiver_mark_dist
        = rec->selected_target.isValid()
        ? nearestOpponentDist( wm, rec->selected_target )
        : -1.0;
    if ( selected_is_pass )
    {
        ++rec->selected_pass_decision_count;
        if ( selected_is_progressive && std::strcmp( rec->selected_lane, "center" ) == 0 )
        {
            ++rec->selected_pass_forward_center_count;
        }
        if ( selected_breaks_first_line )
        {
            ++rec->selected_pass_breaks_first_line_count;
        }
        if ( selected_is_progressive && ! selected_breaks_first_line )
        {
            ++rec->selected_pass_forward_non_linebreak_count;
        }
        const bool selected_tier1
            = rec->selected_safe_with_noise
            && rec->selected_pass_target_x_gain > 3.0
            && rec->selected_danger_eval <= 0;
        const bool selected_tier2
            = selected_tier1
            && ( std::strcmp( rec->selected_lane, "center" ) == 0
                 || std::strcmp( rec->selected_lane, "half_space" ) == 0 );
        const bool selected_tier3
            = selected_tier2
            && rec->selected_target_dist_to_goal >= 0.0
            && rec->selected_target_dist_to_goal < 35.0;
        const bool selected_tier4
            = selected_tier2 && selected_breaks_first_line;
        if ( selected_tier4 ) rec->selected_pass_tier = 4;
        else if ( selected_tier3 ) rec->selected_pass_tier = 3;
        else if ( selected_tier2 ) rec->selected_pass_tier = 2;
        else if ( selected_tier1 ) rec->selected_pass_tier = 1;
        else rec->selected_pass_tier = 0;
    }
    const bool selected_policy_a
        = selected_is_pass && selected_is_backward && ! selected_breaks_first_line;
    const bool selected_policy_b
        = selected_is_pass
        && ( selected_is_backward || selected_is_lateral || selected_is_wing )
        && ! selected_breaks_first_line;

    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator
              it = first_step_candidates.begin();
          it != first_step_candidates.end();
          ++it )
    {
        if ( it->pair.action().category() == CooperativeAction::Pass )
        {
            ++rec->first_step_pass_total;
        }

        LineBreakPassCandidateDiag diag;
        diagnoseLineBreakPassCandidate( wm,
                                        carrier_pos,
                                        line,
                                        alt,
                                        setting,
                                        min_score,
                                        *it,
                                        &diag );
        if ( ! diag.is_pass )
        {
            continue;
        }

        ++rec->pass_candidates_inspected;
        ++rec->total_pass_candidates;
        updateMax( diag.receiver_pos.x, &rec->max_pass_target_x );
        updateMax( diag.target_x_gain, &rec->max_target_x_gain );

        if ( diag.target_x_gain > 1.0 )
        {
            ++rec->pass_forward_count;
            updateMax( diag.receiver_pos.x, &rec->max_forward_pass_target_x );
        }
        if ( diag.receiver_pos.x > carrier_pos.x )
        {
            ++rec->pass_target_gt_carrier_count;
        }
        if ( diag.receiver_pos.x > carrier_pos.x + 3.0 )
        {
            ++rec->pass_target_gt_carrier_plus3_count;
        }
        if ( diag.receiver_pos.x > carrier_pos.x + 5.0 )
        {
            ++rec->pass_target_gt_carrier_plus5_count;
        }
        if ( line.line_x > -500.0 && diag.receiver_pos.x > line.line_x )
        {
            ++rec->pass_target_gt_def_line_count;
        }
        if ( line.line_x > -500.0 && diag.receiver_pos.x > line.line_x + 0.5 )
        {
            ++rec->pass_target_gt_def_line_plus05_count;
        }
        if ( line.line_x > -500.0
             && diag.receiver_pos.x > carrier_pos.x
             && diag.receiver_pos.x <= line.line_x )
        {
            ++rec->pass_target_between_carrier_and_def_line_count;
        }
        if ( diag.center_or_half )
        {
            ++rec->pass_center_half_count;
            updateMax( diag.receiver_pos.x, &rec->max_center_half_pass_target_x );
        }
        if ( diag.breaks_line_v1 )
        {
            ++rec->pass_breaks_line_v1_count;
        }
        if ( diag.breaks_line_v2 )
        {
            ++rec->pass_breaks_line_v2_count;
            ++rec->raw_breaks_line_v2_count;
        }
        if ( diag.breaks_current_line )
        {
            ++rec->pass_breaks_current_line_count;
        }
        if ( diag.breaks_first_line )
        {
            ++rec->pass_breaks_first_line_count;
        }
        if ( diag.breaks_second_line )
        {
            ++rec->pass_breaks_second_line_count;
        }
        if ( diag.breaks_backline )
        {
            ++rec->pass_breaks_backline_count;
        }
        if ( diag.safe )
        {
            ++rec->pass_safe_count;
            updateMax( diag.receiver_pos.x, &rec->max_safe_pass_target_x );
            updateMax( diag.target_x_gain, &rec->max_safe_target_x_gain );
            if ( diag.target_x_gain > 0.0 )
            {
                ++rec->pass_safe_forward_count;
            }
            if ( diag.center_or_half )
            {
                ++rec->pass_safe_center_half_count;
                updateMax( diag.receiver_pos.x,
                           &rec->max_safe_center_half_pass_target_x );
            }
            if ( diag.breaks_first_line )
            {
                ++rec->safe_pass_breaks_first_line_count;
            }
        }
        if ( diag.breaks_first_line && diag.center_or_half )
        {
            ++rec->center_half_pass_breaks_first_line_count;
            if ( diag.safe )
            {
                ++rec->safe_center_half_pass_breaks_first_line_count;
            }
        }
        if ( diag.within_margin )
        {
            ++rec->pass_within_margin_count;
        }
        const bool mark_ok
            = diag.receiver_mark_dist < 0.0
            || diag.receiver_mark_dist
                   >= setting->mLineBreakPassPreferenceMaxReceiverMarkDist;
        if ( diag.breaks_line_v2 && diag.forward_enough )
        {
            ++rec->pass_v2_breaks_and_forward_count;
        }
        if ( diag.breaks_line_v2 && diag.forward_enough && diag.center_or_half )
        {
            ++rec->pass_v2_breaks_forward_center_half_count;
        }
        if ( diag.breaks_line_v2 && diag.forward_enough
             && diag.center_or_half && diag.safe )
        {
            ++rec->pass_v2_breaks_forward_center_half_safe_count;
        }

        const bool within_margin_5 = ( it->evaluation + 1.0e-6 >= selected_eval - 5.0 );
        const bool within_margin_8 = ( it->evaluation + 1.0e-6 >= selected_eval - 8.0 );
        const bool within_margin_10 = ( it->evaluation + 1.0e-6 >= selected_eval - 10.0 );
        const double cand_goal_dist_ladder = dist_to_goal( diag.target );
        const bool tier1_ok
            = diag.safe_with_noise
            && diag.target_x_gain > 3.0
            && diag.danger_eval <= 0
            && mark_ok
            && diag.offside;
        const bool tier2_ok
            = tier1_ok
            && ( std::strcmp( diag.lane, "center" ) == 0
                 || std::strcmp( diag.lane, "half_space" ) == 0 );
        const bool tier3_ok
            = tier2_ok
            && ( ( cand_goal_dist_ladder >= 0.0 && cand_goal_dist_ladder < 35.0 )
                 || ( rec->selected_target_dist_to_goal >= 0.0
                      && cand_goal_dist_ladder >= 0.0
                      && cand_goal_dist_ladder <= rec->selected_target_dist_to_goal - 5.0 ) );
        const bool tier4_ok = tier2_ok && diag.breaks_first_line;
        if ( tier1_ok )
        {
            ++rec->ladder_tier1_candidate_count;
            if ( ! ladder_best_tier1 || it->evaluation > ladder_best_tier1->evaluation )
            {
                ladder_best_tier1 = &(*it);
                ladder_best_tier1_diag = diag;
            }
        }
        if ( tier2_ok )
        {
            ++rec->ladder_tier2_candidate_count;
            if ( ! ladder_best_tier2 || it->evaluation > ladder_best_tier2->evaluation )
            {
                ladder_best_tier2 = &(*it);
                ladder_best_tier2_diag = diag;
            }
        }
        if ( tier3_ok )
        {
            ++rec->ladder_tier3_candidate_count;
            if ( ! ladder_best_tier3 || it->evaluation > ladder_best_tier3->evaluation )
            {
                ladder_best_tier3 = &(*it);
                ladder_best_tier3_diag = diag;
            }
        }
        if ( tier4_ok )
        {
            ++rec->ladder_tier4_candidate_count;
            if ( ! ladder_best_tier4 || it->evaluation > ladder_best_tier4->evaluation )
            {
                ladder_best_tier4 = &(*it);
                ladder_best_tier4_diag = diag;
            }
        }
        if ( diag.breaks_first_line ) { ++rec->first_line_break_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 3.0 ) { ++rec->first_line_forward_gain3_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 5.0 ) { ++rec->first_line_forward_gain5_count; }
        if ( diag.breaks_first_line && diag.center_or_half ) { ++rec->first_line_center_half_count; }
        if ( diag.breaks_first_line && diag.safe ) { ++rec->first_line_safe_count; }
        if ( diag.breaks_first_line && diag.offside ) { ++rec->first_line_onside_count; }
        if ( diag.breaks_first_line && mark_ok ) { ++rec->first_line_mark_ok_count; }
        if ( diag.breaks_first_line && within_margin_5 ) { ++rec->first_line_margin5_count; }
        if ( diag.breaks_first_line && within_margin_8 ) { ++rec->first_line_margin8_count; }
        if ( diag.breaks_first_line && within_margin_10 ) { ++rec->first_line_margin10_count; }
        const bool core_gain3
            = diag.breaks_first_line
            && diag.target_x_gain >= 3.0
            && diag.center_or_half
            && diag.safe
            && mark_ok
            && diag.offside;
        const bool core_gain5
            = diag.breaks_first_line
            && diag.target_x_gain >= 5.0
            && diag.center_or_half
            && diag.safe
            && mark_ok
            && diag.offside;
        const bool first_line_center_half_gain3
            = diag.breaks_first_line
            && diag.target_x_gain >= 3.0
            && diag.center_or_half;
        const bool first_line_center_half_gain5
            = diag.breaks_first_line
            && diag.target_x_gain >= 5.0
            && diag.center_or_half;
        const bool safety_danger_ok = diag.danger_eval <= 0;
        const bool safety_marking_ok = mark_ok;
        const bool safety_intercept_ok = diag.intercept_ok;
        const bool safety_congestion_ok = diag.congestion_ok;
        const bool safety_score_margin_ok = diag.within_margin;
        const bool safety_all_except_danger
            = safety_marking_ok && safety_intercept_ok
            && safety_congestion_ok && safety_score_margin_ok;
        const bool safety_all_except_intercept
            = safety_danger_ok && safety_marking_ok
            && safety_congestion_ok && safety_score_margin_ok;
        const bool safety_all_except_marking
            = safety_danger_ok && safety_intercept_ok
            && safety_congestion_ok && safety_score_margin_ok;
        const bool safety_all_except_congestion
            = safety_danger_ok && safety_marking_ok
            && safety_intercept_ok && safety_score_margin_ok;
        if ( first_line_center_half_gain3 ) { ++rec->first_line_center_half_gain3_count; }
        if ( first_line_center_half_gain5 ) { ++rec->first_line_center_half_gain5_count; }
        if ( first_line_center_half_gain3 && diag.safe_with_noise )
        {
            ++rec->first_line_center_half_safe_with_noise_count;
            if ( diag.generator_opp_minus_ball_step >= 0 ) { ++rec->first_line_center_half_safe_margin_ge_0_count; }
            if ( diag.generator_opp_minus_ball_step >= 1 ) { ++rec->first_line_center_half_safe_margin_ge_1_count; }
            if ( diag.generator_opp_minus_ball_step >= 2 ) { ++rec->first_line_center_half_safe_margin_ge_2_count; }
            if ( diag.pass_type && std::strstr( diag.pass_type, "strictLead" ) )
            {
                ++rec->first_line_center_half_safe_pass_type_strict_lead_count;
            }
            else if ( diag.pass_type && std::strstr( diag.pass_type, "lead" ) )
            {
                ++rec->first_line_center_half_safe_pass_type_lead_count;
            }
            else if ( diag.pass_type && std::strstr( diag.pass_type, "through" ) )
            {
                ++rec->first_line_center_half_safe_pass_type_through_count;
            }
            else if ( diag.pass_type && std::strstr( diag.pass_type, "direct" ) )
            {
                ++rec->first_line_center_half_safe_pass_type_direct_count;
            }
            else
            {
                ++rec->first_line_center_half_safe_pass_type_other_count;
            }
            if ( diag.receiver_unum == 9 ) ++rec->first_line_center_half_safe_receiver_9_count;
            if ( diag.receiver_unum == 10 ) ++rec->first_line_center_half_safe_receiver_10_count;
            if ( diag.receiver_unum == 11 ) ++rec->first_line_center_half_safe_receiver_11_count;
            if ( ! best_safe_first_line_candidate
                 || it->evaluation > best_safe_first_line_candidate->evaluation )
            {
                best_safe_first_line_candidate = &(*it);
                best_safe_first_line_diag = diag;
            }
        }
        if ( first_line_center_half_gain3 && safety_danger_ok ) { ++rec->safety_passes_danger_eval_ok_count; }
        if ( first_line_center_half_gain3 && safety_marking_ok ) { ++rec->safety_passes_receiver_mark_ok_count; }
        if ( first_line_center_half_gain3 && safety_intercept_ok ) { ++rec->safety_passes_intercept_ok_count; }
        if ( first_line_center_half_gain3 && safety_congestion_ok ) { ++rec->safety_passes_congestion_ok_count; }
        if ( first_line_center_half_gain3 && safety_score_margin_ok ) { ++rec->safety_passes_score_margin_ok_count; }
        if ( first_line_center_half_gain3 && ! safety_danger_ok && safety_all_except_danger ) { ++rec->safety_passes_all_except_danger_count; }
        if ( first_line_center_half_gain3 && ! safety_intercept_ok && safety_all_except_intercept ) { ++rec->safety_passes_all_except_intercept_count; }
        if ( first_line_center_half_gain3 && ! safety_marking_ok && safety_all_except_marking ) { ++rec->safety_passes_all_except_marking_count; }
        if ( first_line_center_half_gain3 && ! safety_congestion_ok && safety_all_except_congestion ) { ++rec->safety_passes_all_except_congestion_count; }
        if ( first_line_center_half_gain3 && ! safety_intercept_ok )
        {
            ++rec->intercept_fail_total;
            if ( diag.pass_type && std::strstr( diag.pass_type, "strictDirect" ) )
            {
                ++rec->safe_with_noise_false_pass_type_direct_count;
            }
            else if ( diag.pass_type && std::strstr( diag.pass_type, "strictLead" ) )
            {
                ++rec->safe_with_noise_false_pass_type_lead_count;
            }
            else if ( diag.pass_type && std::strstr( diag.pass_type, "strictThrough" ) )
            {
                ++rec->safe_with_noise_false_pass_type_through_count;
            }
            else
            {
                ++rec->safe_with_noise_false_pass_type_other_count;
            }
            const char * r = ( diag.safe_with_noise_reason
                               && diag.safe_with_noise_reason[0] != '\0' )
                ? diag.safe_with_noise_reason
                : diag.intercept_reason;
            if ( std::strcmp( r, "opponent_reaches_before_receiver" ) == 0 )
            {
                ++rec->safe_with_noise_reason_opponent_reaches_before_receiver_count;
            }
            else if ( std::strcmp( r, "opponent_same_cycle" ) == 0 )
            {
                ++rec->safe_with_noise_reason_opponent_same_cycle_count;
            }
            else if ( std::strcmp( r, "opponent_close_to_path" ) == 0 )
            {
                ++rec->safe_with_noise_reason_opponent_close_to_path_count;
            }
            else if ( std::strcmp( r, "target_congested" ) == 0 )
            {
                ++rec->safe_with_noise_reason_target_congested_count;
            }
            else if ( std::strcmp( r, "receiver_uncertain" ) == 0 )
            {
                ++rec->safe_with_noise_reason_receiver_uncertain_count;
            }
            else if ( std::strcmp( r, "opponent_uncertain" ) == 0 )
            {
                ++rec->safe_with_noise_reason_opponent_uncertain_count;
            }
            else if ( std::strcmp( r, "speed_or_distance_limit" ) == 0 )
            {
                ++rec->safe_with_noise_reason_speed_or_distance_limit_count;
            }
            else if ( std::strcmp( r, "safe_without_noise_but_noise_blocks" ) == 0 )
            {
                ++rec->safe_with_noise_reason_noise_blocks_count;
            }
            else if ( std::strcmp( r, "path_congestion" ) == 0 )
            {
                ++rec->safe_with_noise_reason_path_congestion_count;
            }
            else
            {
                ++rec->safe_with_noise_reason_unknown_count;
            }
            if ( diag.opp_can_intercept_before_kick )
            {
                ++rec->opp_can_intercept_before_kick_true_count;
            }
            if ( diag.opp_can_intercept_before_kick_maybe )
            {
                ++rec->opp_can_intercept_before_kick_maybe_true_count;
            }
            if ( diag.intercept_cycle_diff < 0 )
            {
                ++rec->intercept_opponent_reach_diff_negative_count;
                ++rec->intercept_opponent_reaches_before_receiver_count;
                if ( diag.intercept_cycle_diff == -1 )
                {
                    ++rec->intercept_opponent_beats_by_1_count;
                }
                else if ( diag.intercept_cycle_diff <= -2 )
                {
                    ++rec->intercept_opponent_beats_by_2plus_count;
                }
            }
            if ( diag.intercept_cycle_diff == 0 )
            {
                ++rec->intercept_opponent_same_cycle_count;
                ++rec->intercept_opponent_reach_diff_0_count;
            }
            else if ( diag.intercept_cycle_diff == 1 )
            {
                ++rec->intercept_opponent_reach_diff_1_count;
            }
            else if ( diag.intercept_cycle_diff == 2 )
            {
                ++rec->intercept_opponent_reach_diff_2_count;
            }
            else if ( diag.intercept_cycle_diff >= 3 )
            {
                ++rec->intercept_opponent_reach_diff_3plus_count;
            }
            if ( diag.safe_without_noise && ! diag.safe_with_noise )
            {
                ++rec->safe_without_noise_true_but_safe_with_noise_false_count;
            }
            if ( std::strcmp( diag.intercept_reason, "receiver_uncertain" ) == 0 )
            {
                ++rec->receiver_uncertainty_fail_count;
            }
            if ( std::strcmp( diag.intercept_reason, "opponent_uncertain" ) == 0 )
            {
                ++rec->opponent_uncertainty_fail_count;
            }
            if ( diag.first_speed < 2.0 || diag.pass_distance > 30.0 )
            {
                ++rec->speed_too_low_or_path_long_count;
            }
            if ( diag.intercept_cycle_diff >= 0 )
            {
                ++rec->would_be_safe_if_allow_same_cycle_count;
            }
            if ( diag.intercept_cycle_diff >= -1 )
            {
                ++rec->would_be_safe_if_require_opp_beats_by_2_cycles_count;
            }
            if ( diag.safe_without_noise )
            {
                ++rec->would_be_safe_if_safe_without_noise_count;
            }
            if ( ! diag.opp_can_intercept_before_kick )
            {
                ++rec->would_be_safe_if_ignore_maybe_flag_count;
            }
            if ( diag.receiver_mark_dist > 5.0 )
            {
                ++rec->would_be_safe_if_receiver_mark_dist_gt_5_count;
            }
            if ( diag.first_speed >= 0.95 * diag.ball_speed_max )
            {
                ++rec->would_be_safe_if_first_speed_max_count;
            }
        }
        if ( diag.breaks_first_line && diag.target_x_gain >= 3.0 ) { ++rec->first_line_only_gain3_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 3.0 && diag.center_or_half ) { ++rec->first_line_gain3_center_half_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 3.0 && diag.center_or_half && diag.safe ) { ++rec->first_line_gain3_center_half_safe_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 3.0 && diag.center_or_half && diag.safe && diag.offside ) { ++rec->first_line_gain3_center_half_safe_onside_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 3.0 && diag.center_or_half && diag.safe && diag.offside && mark_ok ) { ++rec->first_line_gain3_center_half_safe_onside_mark_ok_count; }
        if ( core_gain3 && within_margin_5 ) { ++rec->first_line_gain3_center_half_safe_onside_mark_ok_margin5_count; }
        if ( core_gain3 && within_margin_8 ) { ++rec->first_line_gain3_center_half_safe_onside_mark_ok_margin8_count; }
        if ( core_gain3 && within_margin_10 ) { ++rec->first_line_gain3_center_half_safe_onside_mark_ok_margin10_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 5.0 ) { ++rec->first_line_only_gain5_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 5.0 && diag.center_or_half ) { ++rec->first_line_gain5_center_half_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 5.0 && diag.center_or_half && diag.safe ) { ++rec->first_line_gain5_center_half_safe_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 5.0 && diag.center_or_half && diag.safe && diag.offside ) { ++rec->first_line_gain5_center_half_safe_onside_count; }
        if ( diag.breaks_first_line && diag.target_x_gain >= 5.0 && diag.center_or_half && diag.safe && diag.offside && mark_ok ) { ++rec->first_line_gain5_center_half_safe_onside_mark_ok_count; }
        if ( core_gain5 && within_margin_5 ) { ++rec->first_line_gain5_center_half_safe_onside_mark_ok_margin5_count; }
        if ( core_gain5 && within_margin_8 ) { ++rec->first_line_gain5_center_half_safe_onside_mark_ok_margin8_count; }
        if ( core_gain5 && within_margin_10 ) { ++rec->first_line_gain5_center_half_safe_onside_mark_ok_margin10_count; }
        if ( selected_is_backward && core_gain3 && within_margin_5 ) { ++rec->selected_backward_and_candidate_margin5; }
        if ( selected_is_backward && core_gain3 && within_margin_8 ) { ++rec->selected_backward_and_candidate_margin8; }
        if ( selected_is_backward && core_gain3 && within_margin_10 ) { ++rec->selected_backward_and_candidate_margin10; }
        if ( ( selected_is_backward || selected_is_lateral || selected_is_wing ) && core_gain3 && within_margin_5 ) { ++rec->selected_backward_lateral_wing_and_candidate_margin5; }
        if ( ( selected_is_backward || selected_is_lateral || selected_is_wing ) && core_gain3 && within_margin_8 ) { ++rec->selected_backward_lateral_wing_and_candidate_margin8; }
        if ( ( selected_is_backward || selected_is_lateral || selected_is_wing ) && core_gain3 && within_margin_10 ) { ++rec->selected_backward_lateral_wing_and_candidate_margin10; }
        if ( selected_policy_a && core_gain5 && within_margin_5 ) { has_firstline_m5_gain5_a = true; }
        if ( selected_policy_a && core_gain5 && within_margin_8 ) { has_firstline_m8_gain5_a = true; }
        if ( selected_policy_a && core_gain5 && within_margin_10 ) { has_firstline_m10_gain5_a = true; }
        if ( selected_policy_a && core_gain3 && within_margin_5 ) { has_firstline_m5_gain3_a = true; }
        if ( selected_policy_a && core_gain3 && within_margin_8 ) { has_firstline_m8_gain3_a = true; }
        if ( selected_policy_a && core_gain3 && within_margin_10 ) { has_firstline_m10_gain3_a = true; }
        if ( selected_policy_b && core_gain5 && within_margin_5 ) { has_firstline_m5_gain5_b = true; }
        if ( selected_policy_b && core_gain5 && within_margin_8 ) { has_firstline_m8_gain5_b = true; }
        if ( selected_policy_b && core_gain5 && within_margin_10 ) { has_firstline_m10_gain5_b = true; }
        if ( selected_policy_b && core_gain3 && within_margin_5 ) { has_firstline_m5_gain3_b = true; }
        if ( selected_policy_b && core_gain3 && within_margin_8 ) { has_firstline_m8_gain3_b = true; }
        if ( selected_policy_b && core_gain3 && within_margin_10 ) { has_firstline_m10_gain3_b = true; }
        const bool generator_trusted_candidate_margin5
            = diag.breaks_first_line
            && diag.target_x_gain >= 3.0
            && diag.center_or_half
            && diag.safe_with_noise
            && diag.generator_opp_minus_ball_step >= 0
            && mark_ok
            && within_margin_5;
        if ( generator_trusted_candidate_margin5 )
        {
            has_generator_trusted_candidate_margin5 = true;
            if ( ! best_generator_trusted_candidate_margin5
                 || it->evaluation > best_generator_trusted_candidate_margin5->evaluation )
            {
                best_generator_trusted_candidate_margin5 = &(*it);
            }
        }
        const bool upgrade_base_ok
            = selected_is_pass
            && diag.safe_with_noise
            && diag.generator_opp_minus_ball_step >= 0
            && diag.danger_eval <= 0
            && mark_ok
            && diag.offside;
        const bool selected_lane_wing
            = std::strcmp( rec->selected_lane, "wing" ) == 0;
        const bool candidate_center_half
            = std::strcmp( diag.lane, "center" ) == 0
            || std::strcmp( diag.lane, "half_space" ) == 0;
        const bool selected_enters_35
            = rec->selected_target_dist_to_goal >= 0.0
            && rec->selected_target_dist_to_goal <= 35.0;
        const bool selected_enters_30
            = rec->selected_target_dist_to_goal >= 0.0
            && rec->selected_target_dist_to_goal <= 30.0;
        const double cand_goal_dist = dist_to_goal( diag.target );
        const bool candidate_enters_35
            = cand_goal_dist >= 0.0 && cand_goal_dist <= 35.0;
        const bool candidate_enters_30
            = cand_goal_dist >= 0.0 && cand_goal_dist <= 30.0;
        const bool candidate_attacker_receiver
            = ( diag.receiver_unum == 9 || diag.receiver_unum == 10 || diag.receiver_unum == 11 )
            && candidate_enters_35;
        const bool has_improvement
            = ( diag.breaks_first_line && ! selected_breaks_first_line )
            || ( diag.target_x_gain >= rec->selected_pass_target_x_gain + 5.0 )
            || ( cand_goal_dist >= 0.0 && rec->selected_target_dist_to_goal >= 0.0
                 && cand_goal_dist <= rec->selected_target_dist_to_goal - 5.0 )
            || ( candidate_center_half && selected_lane_wing )
            || ( candidate_enters_35 && ! selected_enters_35 )
            || ( candidate_enters_30 && ! selected_enters_30 )
            || candidate_attacker_receiver;
        if ( upgrade_base_ok && has_improvement )
        {
            ++rec->progressive_pass_upgrade_candidate_count;
            if ( it->evaluation + 1.0e-6 >= selected_eval - 3.0
                 && ( ! best_upgrade_margin3 || it->evaluation > best_upgrade_margin3->evaluation ) )
            {
                best_upgrade_margin3 = &(*it);
                best_upgrade_diag_margin3 = diag;
            }
            if ( it->evaluation + 1.0e-6 >= selected_eval - 5.0
                 && ( ! best_upgrade_margin5 || it->evaluation > best_upgrade_margin5->evaluation ) )
            {
                best_upgrade_margin5 = &(*it);
                best_upgrade_diag_margin5 = diag;
            }
            if ( it->evaluation + 1.0e-6 >= selected_eval - 8.0
                 && ( ! best_upgrade_margin8 || it->evaluation > best_upgrade_margin8->evaluation ) )
            {
                best_upgrade_margin8 = &(*it);
                best_upgrade_diag_margin8 = diag;
            }
        }

        const bool fails_safety
            = first_line_center_half_gain3
            && ( ! safety_danger_ok
                 || ! safety_marking_ok
                 || ! safety_intercept_ok
                 || ! safety_congestion_ok );
        if ( fails_safety
             && ( ! best_first_line_candidate
                  || it->evaluation > best_first_line_candidate->evaluation ) )
        {
            best_first_line_candidate = &(*it);
            best_first_line_diag = diag;
        }
        if ( diag.breaks_line_v2 && diag.forward_enough && diag.center_or_half
             && diag.safe && mark_ok && diag.offside && within_margin_5 )
        {
            ++rec->pass_v2_fully_eligible_margin_5_count;
        }
        if ( diag.breaks_line_v2 && diag.forward_enough && diag.center_or_half
             && diag.safe && mark_ok && diag.offside && within_margin_8 )
        {
            ++rec->pass_v2_fully_eligible_margin_8_count;
        }
        if ( diag.breaks_line_v2 && diag.forward_enough && diag.center_or_half
             && diag.safe && mark_ok && diag.offside && within_margin_10 )
        {
            ++rec->pass_v2_fully_eligible_margin_10_count;
        }
        if ( diag.breaks_first_line && diag.forward_enough && diag.center_or_half
             && diag.safe && mark_ok && diag.offside && within_margin_5 )
        {
            ++rec->fully_eligible_first_line_margin_5_count;
        }
        if ( diag.breaks_first_line && diag.forward_enough && diag.center_or_half
             && diag.safe && mark_ok && diag.offside && within_margin_8 )
        {
            ++rec->fully_eligible_first_line_margin_8_count;
        }
        if ( diag.breaks_first_line && diag.forward_enough && diag.center_or_half
             && diag.safe && mark_ok && diag.offside && within_margin_10 )
        {
            ++rec->fully_eligible_first_line_margin_10_count;
        }
        if ( diag.breaks_backline && diag.forward_enough && diag.center_or_half
             && diag.safe && mark_ok && diag.offside && within_margin_5 )
        {
            ++rec->fully_eligible_backline_margin_5_count;
        }
        if ( diag.breaks_backline && diag.forward_enough && diag.center_or_half
             && diag.safe && mark_ok && diag.offside && within_margin_8 )
        {
            ++rec->fully_eligible_backline_margin_8_count;
        }
        if ( diag.breaks_backline && diag.forward_enough && diag.center_or_half
             && diag.safe && mark_ok && diag.offside && within_margin_10 )
        {
            ++rec->fully_eligible_backline_margin_10_count;
        }

        updateLineNearMiss( &rec->near_miss_current_line,
                            diag,
                            alt.line_current_x,
                            selected_eval );
        updateLineNearMiss( &rec->near_miss_first_line,
                            diag,
                            alt.line_first_compact_band_x,
                            selected_eval );
        updateLineNearMiss( &rec->near_miss_backline,
                            diag,
                            alt.line_backline_max_x,
                            selected_eval );

        const bool all_but_breaks
            = diag.forward_enough && diag.center_or_half && diag.safe
            && diag.within_margin && diag.offside && mark_ok && ! diag.breaks_line_v2;
        const bool all_but_safe
            = diag.forward_enough && diag.center_or_half && diag.breaks_line_v2
            && diag.within_margin && diag.offside && mark_ok && ! diag.safe;
        const bool all_but_margin
            = diag.forward_enough && diag.center_or_half && diag.breaks_line_v2
            && diag.safe && diag.offside && mark_ok && ! diag.within_margin;
        const bool all_but_center_lane
            = diag.forward_enough && diag.breaks_line_v2
            && diag.safe && diag.within_margin && diag.offside && mark_ok
            && ! diag.center_or_half;
        const bool all_but_forward_gain
            = diag.center_or_half && diag.breaks_line_v2
            && diag.safe && diag.within_margin && diag.offside && mark_ok
            && ! diag.forward_enough;
        if ( all_but_breaks ) { ++rec->pass_all_but_breaks_line_count; }
        if ( all_but_safe ) { ++rec->pass_all_but_safety_count; }
        if ( all_but_margin ) { ++rec->pass_all_but_score_margin_count; }
        if ( all_but_center_lane ) { ++rec->pass_all_but_center_lane_count; }
        if ( all_but_forward_gain ) { ++rec->pass_all_but_forward_gain_count; }

        const bool eligible_v1
            = diag.forward_enough && diag.center_or_half && diag.breaks_line_v1
            && diag.safe && mark_ok && diag.offside && diag.within_margin;
        const bool eligible_v2
            = diag.forward_enough && diag.center_or_half && diag.breaks_line_v2
            && diag.safe && mark_ok && diag.offside && diag.within_margin;

        if ( eligible_v1 )
        {
            ++rec->pass_fully_eligible_count;
            rec->eligible_candidate_existed = true;
            if ( best_replacement_v1 == 0
                 || it->evaluation > best_replacement_v1->evaluation )
            {
                best_replacement_v1 = &(*it);
                best_target_x_gain_v1 = diag.target_x_gain;
                best_breaks_line_v1 = diag.breaks_line_v1;
                best_receiver_mark_dist_v1 = diag.receiver_mark_dist;
            }
        }
        if ( eligible_v2 )
        {
            if ( best_replacement_v2 == 0
                 || it->evaluation > best_replacement_v2->evaluation )
            {
                best_replacement_v2 = &(*it);
            }
        }
        if ( !eligible_v1 && !eligible_v2 )
        {
            const int rank = lineBreakNearMissRank( diag );
            if ( rank > near_miss_rank
                 || ( rank == near_miss_rank
                      && diag.evaluation > near_miss_score ) )
            {
                near_miss_rank = rank;
                near_miss_score = diag.evaluation;
                rec->near_miss.valid = true;
                rec->near_miss.receiver_unum = diag.receiver_unum;
                rec->near_miss.target = diag.target;
                rec->near_miss.lane = diag.lane;
                rec->near_miss.score = diag.evaluation;
                rec->near_miss.score_gap_to_selected
                    = diag.evaluation - selected_eval;
                rec->near_miss.target_x_gain = diag.target_x_gain;
                rec->near_miss.breaks_line_v1 = diag.breaks_line_v1;
                rec->near_miss.breaks_line_v2 = diag.breaks_line_v2;
                rec->near_miss.defensive_line_x = diag.defensive_line_x;
                rec->near_miss.target_x = diag.target.x;
                rec->near_miss.carrier_x = carrier_pos.x;
                rec->near_miss.opponents_between_ball_and_goal
                    = diag.opponents_between_ball_and_goal;
                rec->near_miss.compact_line_count = diag.compact_line_count;
                rec->near_miss.receiver_lane = diag.lane;
                rec->near_miss.receiver_mark_dist = diag.receiver_mark_dist;
                rec->near_miss.danger_eval = diag.danger_eval;
                rec->near_miss.safe_candidate = diag.safe;
                rec->near_miss.offside = diag.offside;
                rec->near_miss.rejection_reasons_v1 = diag.rejection_reasons_v1;
                rec->near_miss.rejection_reasons_v2 = diag.rejection_reasons_v2;
            }
        }
    }

    rec->would_apply_first_line_m5_gain5_a = has_firstline_m5_gain5_a;
    rec->would_apply_first_line_m8_gain5_a = has_firstline_m8_gain5_a;
    rec->would_apply_first_line_m10_gain5_a = has_firstline_m10_gain5_a;
    rec->would_apply_first_line_m5_gain3_a = has_firstline_m5_gain3_a;
    rec->would_apply_first_line_m8_gain3_a = has_firstline_m8_gain3_a;
    rec->would_apply_first_line_m10_gain3_a = has_firstline_m10_gain3_a;
    rec->would_apply_first_line_m5_gain5_b = has_firstline_m5_gain5_b;
    rec->would_apply_first_line_m8_gain5_b = has_firstline_m8_gain5_b;
    rec->would_apply_first_line_m10_gain5_b = has_firstline_m10_gain5_b;
    rec->would_apply_first_line_m5_gain3_b = has_firstline_m5_gain3_b;
    rec->would_apply_first_line_m8_gain3_b = has_firstline_m8_gain3_b;
    rec->would_apply_first_line_m10_gain3_b = has_firstline_m10_gain3_b;
    rec->would_upgrade_margin3 = ( best_upgrade_margin3 != 0 );
    rec->would_upgrade_margin5 = ( best_upgrade_margin5 != 0 );
    rec->would_upgrade_margin8 = ( best_upgrade_margin8 != 0 );
    auto fill_ladder_best = [&]( const ActionChainFirstStepCandidate * row,
                                 const LineBreakPassCandidateDiag & d,
                                 int * recv,
                                 const char ** lane,
                                 const char ** pass_type,
                                 Vector2D * target,
                                 double * score,
                                 double * base_field_score,
                                 double * gap,
                                 double * xgain,
                                 double * dist_goal,
                                 int * danger_eval,
                                 int * spend_time,
                                 bool * safe_with_noise,
                                 int * norm_margin,
                                 double * receiver_mark_dist )
    {
        if ( ! row ) return;
        if ( recv ) *recv = d.receiver_unum;
        if ( lane ) *lane = d.lane;
        if ( pass_type ) *pass_type = d.pass_type;
        if ( target ) *target = d.target;
        if ( score ) *score = row->evaluation;
        if ( base_field_score ) *base_field_score = row->score_before_centrality;
        if ( gap ) *gap = row->evaluation - selected_eval;
        if ( xgain ) *xgain = d.target_x_gain;
        if ( dist_goal ) *dist_goal = dist_to_goal( d.target );
        if ( danger_eval ) *danger_eval = d.danger_eval;
        if ( spend_time ) *spend_time = d.receiver_reach_cycle;
        if ( safe_with_noise ) *safe_with_noise = d.safe_with_noise;
        if ( norm_margin ) *norm_margin = d.generator_opp_minus_ball_step;
        if ( receiver_mark_dist ) *receiver_mark_dist = d.receiver_mark_dist;
    };
    fill_ladder_best( ladder_best_tier1, ladder_best_tier1_diag,
                      &rec->ladder_best_tier1_receiver,
                      &rec->ladder_best_tier1_lane,
                      &rec->ladder_best_tier1_pass_type,
                      &rec->ladder_best_tier1_target,
                      &rec->ladder_best_tier1_score,
                      &rec->ladder_best_tier1_base_field_score,
                      &rec->ladder_best_tier1_score_gap,
                      &rec->ladder_best_tier1_x_gain,
                      &rec->ladder_best_tier1_dist_to_goal,
                      &rec->ladder_best_tier1_danger_eval,
                      &rec->ladder_best_tier1_spend_time,
                      &rec->ladder_best_tier1_safe_with_noise,
                      &rec->ladder_best_tier1_normalized_intercept_margin,
                      &rec->ladder_best_tier1_receiver_mark_dist );
    fill_ladder_best( ladder_best_tier2, ladder_best_tier2_diag,
                      &rec->ladder_best_tier2_receiver,
                      &rec->ladder_best_tier2_lane,
                      &rec->ladder_best_tier2_pass_type,
                      &rec->ladder_best_tier2_target,
                      &rec->ladder_best_tier2_score,
                      &rec->ladder_best_tier2_base_field_score,
                      &rec->ladder_best_tier2_score_gap,
                      &rec->ladder_best_tier2_x_gain,
                      &rec->ladder_best_tier2_dist_to_goal,
                      &rec->ladder_best_tier2_danger_eval,
                      &rec->ladder_best_tier2_spend_time,
                      &rec->ladder_best_tier2_safe_with_noise,
                      &rec->ladder_best_tier2_normalized_intercept_margin,
                      &rec->ladder_best_tier2_receiver_mark_dist );
    fill_ladder_best( ladder_best_tier3, ladder_best_tier3_diag,
                      &rec->ladder_best_tier3_receiver,
                      &rec->ladder_best_tier3_lane,
                      &rec->ladder_best_tier3_pass_type,
                      &rec->ladder_best_tier3_target,
                      &rec->ladder_best_tier3_score,
                      &rec->ladder_best_tier3_base_field_score,
                      &rec->ladder_best_tier3_score_gap,
                      &rec->ladder_best_tier3_x_gain,
                      &rec->ladder_best_tier3_dist_to_goal,
                      &rec->ladder_best_tier3_danger_eval,
                      &rec->ladder_best_tier3_spend_time,
                      &rec->ladder_best_tier3_safe_with_noise,
                      &rec->ladder_best_tier3_normalized_intercept_margin,
                      &rec->ladder_best_tier3_receiver_mark_dist );
    fill_ladder_best( ladder_best_tier4, ladder_best_tier4_diag,
                      &rec->ladder_best_tier4_receiver,
                      &rec->ladder_best_tier4_lane,
                      &rec->ladder_best_tier4_pass_type,
                      &rec->ladder_best_tier4_target,
                      &rec->ladder_best_tier4_score,
                      &rec->ladder_best_tier4_base_field_score,
                      &rec->ladder_best_tier4_score_gap,
                      &rec->ladder_best_tier4_x_gain,
                      &rec->ladder_best_tier4_dist_to_goal,
                      &rec->ladder_best_tier4_danger_eval,
                      &rec->ladder_best_tier4_spend_time,
                      &rec->ladder_best_tier4_safe_with_noise,
                      &rec->ladder_best_tier4_normalized_intercept_margin,
                      &rec->ladder_best_tier4_receiver_mark_dist );
    rec->ladder_best_tier2_x_gain_delta_vs_selected
        = rec->ladder_best_tier2_x_gain - rec->selected_pass_target_x_gain;
    rec->ladder_best_tier3_x_gain_delta_vs_selected
        = rec->ladder_best_tier3_x_gain - rec->selected_pass_target_x_gain;
    rec->ladder_best_tier4_x_gain_delta_vs_selected
        = rec->ladder_best_tier4_x_gain - rec->selected_pass_target_x_gain;
    rec->ladder_best_tier2_goal_dist_delta_vs_selected
        = rec->ladder_best_tier2_dist_to_goal >= 0.0 && rec->selected_target_dist_to_goal >= 0.0
          ? ( rec->ladder_best_tier2_dist_to_goal - rec->selected_target_dist_to_goal ) : 0.0;
    rec->ladder_best_tier3_goal_dist_delta_vs_selected
        = rec->ladder_best_tier3_dist_to_goal >= 0.0 && rec->selected_target_dist_to_goal >= 0.0
          ? ( rec->ladder_best_tier3_dist_to_goal - rec->selected_target_dist_to_goal ) : 0.0;
    rec->ladder_best_tier4_goal_dist_delta_vs_selected
        = rec->ladder_best_tier4_dist_to_goal >= 0.0 && rec->selected_target_dist_to_goal >= 0.0
          ? ( rec->ladder_best_tier4_dist_to_goal - rec->selected_target_dist_to_goal ) : 0.0;
    rec->ladder_best_tier2_danger_delta_vs_selected
        = rec->ladder_best_tier2_danger_eval - rec->selected_danger_eval;
    rec->ladder_best_tier3_danger_delta_vs_selected
        = rec->ladder_best_tier3_danger_eval - rec->selected_danger_eval;
    rec->ladder_best_tier4_danger_delta_vs_selected
        = rec->ladder_best_tier4_danger_eval - rec->selected_danger_eval;
    rec->ladder_best_tier2_spend_time_delta_vs_selected
        = rec->ladder_best_tier2_spend_time - rec->selected_spend_time;
    rec->ladder_best_tier3_spend_time_delta_vs_selected
        = rec->ladder_best_tier3_spend_time - rec->selected_spend_time;
    rec->ladder_best_tier4_spend_time_delta_vs_selected
        = rec->ladder_best_tier4_spend_time - rec->selected_spend_time;
    rec->ladder_best_tier2_safety_margin_delta_vs_selected
        = rec->ladder_best_tier2_normalized_intercept_margin
          - rec->selected_normalized_intercept_margin;
    rec->ladder_best_tier3_safety_margin_delta_vs_selected
        = rec->ladder_best_tier3_normalized_intercept_margin
          - rec->selected_normalized_intercept_margin;
    rec->ladder_best_tier4_safety_margin_delta_vs_selected
        = rec->ladder_best_tier4_normalized_intercept_margin
          - rec->selected_normalized_intercept_margin;
    auto would_upgrade_to_tier = [&]( int tier,
                                      const ActionChainFirstStepCandidate * row,
                                      double margin ) -> bool
    {
        if ( ! row ) return false;
        if ( rec->selected_pass_tier >= tier ) return false;
        return row->evaluation + 1.0e-6 >= selected_eval - margin;
    };
    rec->would_upgrade_to_tier1_margin3
        = would_upgrade_to_tier( 1, ladder_best_tier1, 3.0 );
    rec->would_upgrade_to_tier1_margin5
        = would_upgrade_to_tier( 1, ladder_best_tier1, 5.0 );
    rec->would_upgrade_to_tier1_margin8
        = would_upgrade_to_tier( 1, ladder_best_tier1, 8.0 );
    rec->would_upgrade_to_tier2_margin3
        = would_upgrade_to_tier( 2, ladder_best_tier2, 3.0 );
    rec->would_upgrade_to_tier2_margin5
        = would_upgrade_to_tier( 2, ladder_best_tier2, 5.0 );
    rec->would_upgrade_to_tier2_margin8
        = would_upgrade_to_tier( 2, ladder_best_tier2, 8.0 );
    rec->would_upgrade_to_tier3_margin3
        = would_upgrade_to_tier( 3, ladder_best_tier3, 3.0 );
    rec->would_upgrade_to_tier3_margin5
        = would_upgrade_to_tier( 3, ladder_best_tier3, 5.0 );
    rec->would_upgrade_to_tier3_margin8
        = would_upgrade_to_tier( 3, ladder_best_tier3, 8.0 );
    rec->would_upgrade_to_tier4_margin3
        = would_upgrade_to_tier( 4, ladder_best_tier4, 3.0 );
    rec->would_upgrade_to_tier4_margin5
        = would_upgrade_to_tier( 4, ladder_best_tier4, 5.0 );
    rec->would_upgrade_to_tier4_margin8
        = would_upgrade_to_tier( 4, ladder_best_tier4, 8.0 );
    const LineBreakPassCandidateDiag * upgrade_diag
        = best_upgrade_margin5 ? &best_upgrade_diag_margin5
                               : ( best_upgrade_margin3 ? &best_upgrade_diag_margin3
                                                        : ( best_upgrade_margin8 ? &best_upgrade_diag_margin8 : 0 ) );
    const ActionChainFirstStepCandidate * upgrade_row
        = best_upgrade_margin5 ? best_upgrade_margin5
                               : ( best_upgrade_margin3 ? best_upgrade_margin3
                                                        : best_upgrade_margin8 );
    if ( upgrade_diag && upgrade_row )
    {
        rec->best_upgrade_candidate_valid = true;
        rec->best_upgrade_candidate_receiver_unum = upgrade_diag->receiver_unum;
        rec->best_upgrade_candidate_pass_type = upgrade_diag->pass_type;
        rec->best_upgrade_candidate_receiver_lane = upgrade_diag->lane;
        rec->best_upgrade_candidate_target = upgrade_diag->target;
        rec->best_upgrade_candidate_score = upgrade_row->evaluation;
        rec->best_upgrade_candidate_score_gap = upgrade_row->evaluation - selected_eval;
        rec->best_upgrade_candidate_target_x_gain = upgrade_diag->target_x_gain;
        rec->best_upgrade_candidate_target_dist_to_goal = dist_to_goal( upgrade_diag->target );
        rec->best_upgrade_candidate_normalized_intercept_margin
            = upgrade_diag->generator_opp_minus_ball_step;
        rec->selected_vs_upgrade_score_gap
            = selected_eval - upgrade_row->evaluation;
        rec->selected_vs_upgrade_x_gain_delta
            = upgrade_diag->target_x_gain - rec->selected_pass_target_x_gain;
        rec->selected_vs_upgrade_goal_dist_delta
            = rec->selected_target_dist_to_goal - rec->best_upgrade_candidate_target_dist_to_goal;
        if ( upgrade_diag->breaks_first_line && ! selected_breaks_first_line )
        {
            rec->upgrade_reason = "breaks_line";
            ++rec->progressive_pass_upgrade_reason_breaks_line_count;
        }
        else if ( upgrade_diag->target_x_gain >= rec->selected_pass_target_x_gain + 5.0 )
        {
            rec->upgrade_reason = "more_x_gain";
            ++rec->progressive_pass_upgrade_reason_more_x_gain_count;
        }
        else if ( rec->selected_vs_upgrade_goal_dist_delta >= 5.0 )
        {
            rec->upgrade_reason = "closer_to_goal";
            ++rec->progressive_pass_upgrade_reason_closer_to_goal_count;
        }
        else if ( std::strcmp( rec->selected_lane, "wing" ) == 0
                  && ( std::strcmp( upgrade_diag->lane, "center" ) == 0
                       || std::strcmp( upgrade_diag->lane, "half_space" ) == 0 ) )
        {
            rec->upgrade_reason = "better_lane";
            ++rec->progressive_pass_upgrade_reason_better_lane_count;
        }
        else if ( rec->best_upgrade_candidate_target_dist_to_goal <= 30.0
                  && rec->selected_target_dist_to_goal > 30.0 )
        {
            rec->upgrade_reason = "enters_30m";
            ++rec->progressive_pass_upgrade_reason_enters_30m_count;
        }
        else if ( rec->best_upgrade_candidate_target_dist_to_goal <= 35.0
                  && rec->selected_target_dist_to_goal > 35.0 )
        {
            rec->upgrade_reason = "enters_35m";
            ++rec->progressive_pass_upgrade_reason_enters_35m_count;
        }
        else if ( ( upgrade_diag->receiver_unum == 9
                    || upgrade_diag->receiver_unum == 10
                    || upgrade_diag->receiver_unum == 11 )
                  && rec->best_upgrade_candidate_target_dist_to_goal <= 35.0 )
        {
            rec->upgrade_reason = "attacker_receiver";
            ++rec->progressive_pass_upgrade_reason_attacker_receiver_count;
        }
    }
    if ( has_generator_trusted_candidate_margin5 )
    {
        ++rec->events_with_generator_trusted_candidate_margin5;
        if ( selected.category() == CooperativeAction::Pass )
        {
            ++rec->selected_when_candidate_pass_count;
        }
        else if ( selected.category() == CooperativeAction::Dribble )
        {
            ++rec->selected_when_candidate_dribble_count;
        }
        else if ( selected.category() == CooperativeAction::Hold )
        {
            ++rec->selected_when_candidate_hold_count;
        }
        else if ( selected.category() == CooperativeAction::Shoot )
        {
            ++rec->selected_when_candidate_shoot_count;
        }
        else
        {
            ++rec->selected_when_candidate_other_count;
            ++rec->selected_when_candidate_unknown_count;
        }
        if ( selected_is_pass && selected_is_progressive && ! selected_breaks_first_line )
        {
            ++rec->selected_when_candidate_forward_non_linebreak_pass_count;
        }
        if ( selected_is_pass && selected_is_progressive && selected_is_wing )
        {
            ++rec->selected_when_candidate_forward_wing_pass_count;
        }
        if ( selected_breaks_first_line )
        {
            ++rec->selected_when_candidate_already_breaks_first_line_count;
        }
        if ( selected.category() == CooperativeAction::Shoot )
        {
            ++rec->selected_when_candidate_action_not_replaceable_count;
        }
        const double lb_gap = best_generator_trusted_candidate_margin5
            ? ( selected_eval - best_generator_trusted_candidate_margin5->evaluation )
            : 1.0e10;
        if ( lb_gap > 5.0 )
        {
            ++rec->selected_when_candidate_score_much_better_count;
        }
        if ( selected.category() == CooperativeAction::Dribble )
        {
            ++rec->would_apply_if_replace_dribble_count;
        }
        if ( selected.category() == CooperativeAction::Hold )
        {
            ++rec->would_apply_if_replace_hold_count;
        }
        if ( selected_is_pass && selected_is_progressive && ! selected_breaks_first_line )
        {
            ++rec->would_apply_if_replace_forward_non_linebreak_pass_count;
        }
        if ( selected.category() != CooperativeAction::Shoot )
        {
            ++rec->would_apply_if_replace_any_non_shoot_action_count;
        }
        if ( ! selected_breaks_first_line )
        {
            ++rec->would_apply_if_selected_does_not_break_first_line_count;
        }
        if ( lb_gap <= 5.0 )
        {
            ++rec->would_apply_if_linebreak_score_gap_le_5_count;
        }
        if ( lb_gap <= 8.0 )
        {
            ++rec->would_apply_if_linebreak_score_gap_le_8_count;
        }
        if ( lb_gap <= 10.0 )
        {
            ++rec->would_apply_if_linebreak_score_gap_le_10_count;
        }
    }
    if ( best_first_line_candidate )
    {
        rec->best_first_line_candidate_valid = true;
        rec->best_first_line_candidate_receiver_unum = best_first_line_diag.receiver_unum;
        rec->best_first_line_candidate_pass_type = best_first_line_diag.pass_type;
        rec->best_first_line_candidate_receiver_lane = best_first_line_diag.lane;
        rec->best_first_line_candidate_score = best_first_line_candidate->evaluation;
        rec->best_first_line_candidate_score_gap
            = best_first_line_candidate->evaluation - selected_eval;
        rec->best_first_line_candidate_receiver_mark_dist
            = best_first_line_diag.receiver_mark_dist;
        rec->best_first_line_candidate_target_x_gain
            = best_first_line_diag.target_x_gain;
        rec->best_first_line_candidate_danger_eval
            = best_first_line_diag.danger_eval;
        rec->best_first_line_candidate_safe_candidate
            = best_first_line_diag.safe;
        rec->best_first_line_candidate_safe_with_noise
            = best_first_line_diag.safe_with_noise;
        rec->best_first_line_candidate_safe_with_noise_reason
            = best_first_line_diag.safe_with_noise_reason;
        rec->best_first_line_candidate_safe_without_noise
            = best_first_line_diag.safe_without_noise;
        rec->best_first_line_candidate_intercept_ok
            = best_first_line_diag.intercept_ok;
        rec->best_first_line_candidate_congestion_ok
            = best_first_line_diag.congestion_ok;
        rec->best_first_line_candidate_receiver_reach_cycle
            = best_first_line_diag.receiver_reach_cycle;
        rec->best_first_line_candidate_ball_travel_cycle
            = best_first_line_diag.ball_travel_cycle;
        rec->best_first_line_candidate_generator_ball_move_step
            = best_first_line_diag.generator_ball_move_step;
        rec->best_first_line_candidate_generator_receiver_step
            = best_first_line_diag.generator_receiver_step;
        rec->best_first_line_candidate_generator_opponent_step
            = best_first_line_diag.generator_opponent_step;
        rec->best_first_line_candidate_generator_kick_count
            = best_first_line_diag.generator_kick_count;
        rec->best_first_line_candidate_generator_o_step
            = best_first_line_diag.generator_o_step;
        rec->best_first_line_candidate_generator_self_step
            = best_first_line_diag.generator_self_step;
        rec->best_first_line_candidate_generator_tm_step
            = best_first_line_diag.generator_tm_step;
        rec->best_first_line_candidate_generator_opp_step
            = best_first_line_diag.generator_opp_step;
        rec->best_first_line_candidate_generator_opp_minus_receiver_step
            = best_first_line_diag.generator_opp_minus_receiver_step;
        rec->best_first_line_candidate_generator_opp_minus_ball_step
            = best_first_line_diag.generator_opp_minus_ball_step;
        rec->best_first_line_candidate_generator_opp_minus_kick_count
            = best_first_line_diag.generator_opp_minus_kick_count;
        rec->best_first_line_candidate_opponent_reach_cycle
            = best_first_line_diag.opponent_reach_cycle;
        rec->best_first_line_candidate_opponent_reach_cycle_diff
            = best_first_line_diag.intercept_cycle_diff;
        rec->best_first_line_candidate_opp_can_intercept_before_kick
            = best_first_line_diag.opp_can_intercept_before_kick;
        rec->best_first_line_candidate_opp_can_intercept_before_kick_maybe
            = best_first_line_diag.opp_can_intercept_before_kick_maybe;
        rec->best_first_line_candidate_nearest_opponent_unum_to_path
            = best_first_line_diag.nearest_opponent_unum_to_path;
        rec->best_first_line_candidate_generator_blocking_opponent_unum
            = best_first_line_diag.generator_blocking_opponent_unum;
        rec->best_first_line_candidate_passer_pos
            = best_first_line_diag.passer_pos;
        rec->best_first_line_candidate_ball_start_pos
            = best_first_line_diag.ball_start_pos;
        rec->best_first_line_candidate_target
            = best_first_line_diag.target;
        rec->best_first_line_candidate_receiver_pos
            = best_first_line_diag.receiver_pos;
        rec->best_first_line_candidate_nearest_opponent_pos
            = best_first_line_diag.nearest_opponent_pos;
        rec->best_first_line_candidate_generator_blocking_opponent_pos
            = best_first_line_diag.generator_blocking_opponent_pos;
        rec->best_first_line_candidate_generator_receiver_pos
            = best_first_line_diag.generator_receiver_pos;
        rec->best_first_line_candidate_generator_ball_pos
            = best_first_line_diag.generator_ball_pos;
        rec->best_first_line_candidate_opponent_to_path_min_dist
            = best_first_line_diag.opponent_to_path_min_dist;
        rec->best_first_line_candidate_opponent_to_target_dist
            = best_first_line_diag.opponent_to_target_dist;
        rec->best_first_line_candidate_opponent_to_receiver_dist
            = best_first_line_diag.opponent_to_receiver_dist;
        rec->best_first_line_candidate_intercept_reason
            = best_first_line_diag.intercept_reason;
        rec->best_first_line_candidate_first_speed
            = best_first_line_diag.first_speed;
        rec->best_first_line_candidate_ball_speed_max
            = best_first_line_diag.ball_speed_max;
        rec->best_first_line_candidate_pass_angle
            = best_first_line_diag.pass_angle;
        rec->best_first_line_candidate_receiver_pos_count
            = best_first_line_diag.receiver_pos_count;
        rec->best_first_line_candidate_opponent_pos_count
            = best_first_line_diag.opponent_pos_count;
        rec->best_first_line_candidate_pass_distance
            = best_first_line_diag.pass_distance;
        rec->best_first_line_candidate_target_nearest_opp_dist
            = best_first_line_diag.target_nearest_opp_dist;
        rec->best_first_line_candidate_opponent_count_near_path
            = best_first_line_diag.opponent_count_near_path;
        rec->best_first_line_candidate_opponent_count_near_receiver
            = best_first_line_diag.opponent_count_near_receiver;
        rec->best_first_line_candidate_intercept_cycle_diff
            = best_first_line_diag.intercept_cycle_diff;
        rec->best_first_line_candidate_delta_generator_vs_downstream_receiver
            = best_first_line_diag.generator_receiver_step
            - best_first_line_diag.receiver_reach_cycle;
        rec->best_first_line_candidate_delta_generator_vs_downstream_opponent
            = best_first_line_diag.generator_opponent_step
            - best_first_line_diag.opponent_reach_cycle;
        rec->best_first_line_candidate_delta_generator_vs_downstream_ball
            = best_first_line_diag.generator_ball_move_step
            - best_first_line_diag.ball_travel_cycle;
        rec->best_first_line_candidate_generator_safety_reference
            = "generator: o_step vs step(receiver_ball_arrival)";
        rec->best_first_line_candidate_downstream_safety_reference
            = "downstream: opp_reach_cycle vs receiver_reach_cycle";
        rec->best_first_line_candidate_normalized_intercept_margin
            = best_first_line_diag.generator_opp_minus_ball_step;
        rec->best_first_line_candidate_normalized_intercept_reason
            = best_first_line_diag.safe_with_noise_reason;
        rec->best_first_line_candidate_mismatch_reason = "unknown";
        const bool has_generator_fields
            = best_first_line_diag.generator_receiver_step >= 0
            && best_first_line_diag.generator_opponent_step >= 0
            && best_first_line_diag.generator_ball_move_step >= 0;
        const bool cycles_directly_comparable = false;
        rec->best_first_line_candidate_cycles_directly_comparable
            = cycles_directly_comparable;
        if ( has_generator_fields )
        {
            const bool physical_origin
                = best_first_line_diag.safe_with_noise_reason
                && std::strcmp( best_first_line_diag.safe_with_noise_reason,
                                "opponent_reaches_before_receiver" ) == 0;
            const bool downstream_safe_delta
                = best_first_line_diag.intercept_cycle_diff > 0;
            if ( cycles_directly_comparable )
            {
                ++rec->generator_downstream_comparable_count;
                if ( physical_origin && downstream_safe_delta )
                {
                    ++rec->generator_physical_vs_downstream_safe_count;
                }
            }
            if ( ! cycles_directly_comparable )
            {
                rec->best_first_line_candidate_mismatch_reason
                    = "different_cycle_reference";
                ++rec->mismatch_different_cycle_reference_count;
            }
            else if ( best_first_line_diag.generator_receiver_step
                 != best_first_line_diag.receiver_reach_cycle
                 || best_first_line_diag.generator_opponent_step
                    != best_first_line_diag.opponent_reach_cycle )
            {
                rec->best_first_line_candidate_mismatch_reason
                    = "different_cycle_reference";
                ++rec->mismatch_different_cycle_reference_count;
            }
            else if ( best_first_line_diag.generator_blocking_opponent_unum > 0
                      && best_first_line_diag.nearest_opponent_unum_to_path > 0
                      && best_first_line_diag.generator_blocking_opponent_unum
                         != best_first_line_diag.nearest_opponent_unum_to_path )
            {
                rec->best_first_line_candidate_mismatch_reason
                    = "different_opponent";
                ++rec->mismatch_different_opponent_count;
            }
            else if ( best_first_line_diag.generator_receiver_pos.isValid()
                      && best_first_line_diag.receiver_pos.isValid()
                      && best_first_line_diag.generator_receiver_pos.dist(
                             best_first_line_diag.receiver_pos ) > 1.0 )
            {
                rec->best_first_line_candidate_mismatch_reason
                    = "different_receiver";
                ++rec->mismatch_different_receiver_count;
            }
            else if ( best_first_line_diag.generator_ball_pos.isValid()
                      && best_first_line_diag.passer_pos.isValid()
                      && best_first_line_diag.generator_ball_pos.dist(
                             best_first_line_diag.passer_pos ) > 1.0 )
            {
                rec->best_first_line_candidate_mismatch_reason
                    = "different_target";
                ++rec->mismatch_different_target_count;
            }
            else if ( std::abs( rec->best_first_line_candidate_delta_generator_vs_downstream_ball ) > 1 )
            {
                rec->best_first_line_candidate_mismatch_reason
                    = "different_speed";
                ++rec->mismatch_different_speed_count;
            }
            else
            {
                ++rec->mismatch_unknown_count;
            }
        }
        else
        {
            rec->best_first_line_candidate_mismatch_reason
                = "missing_generator_fields";
            ++rec->mismatch_missing_generator_fields_count;
        }
        const bool best_mark_ok
            = best_first_line_diag.receiver_mark_dist < 0.0
            || best_first_line_diag.receiver_mark_dist
                   >= setting->mLineBreakPassPreferenceMaxReceiverMarkDist;
        const bool best_margin5
            = best_first_line_candidate->evaluation + 1.0e-6 >= selected_eval - 5.0;
        const bool best_margin8
            = best_first_line_candidate->evaluation + 1.0e-6 >= selected_eval - 8.0;
        const bool best_margin10
            = best_first_line_candidate->evaluation + 1.0e-6 >= selected_eval - 10.0;
        rec->best_first_line_candidate_breaks_first_line = best_first_line_diag.breaks_first_line;
        rec->best_first_line_candidate_gain3_ok = best_first_line_diag.target_x_gain >= 3.0;
        rec->best_first_line_candidate_gain5_ok = best_first_line_diag.target_x_gain >= 5.0;
        rec->best_first_line_candidate_center_half_ok = best_first_line_diag.center_or_half;
        rec->best_first_line_candidate_safe_ok = best_first_line_diag.safe;
        rec->best_first_line_candidate_onside_ok = best_first_line_diag.offside;
        rec->best_first_line_candidate_mark_ok = best_mark_ok;
        rec->best_first_line_candidate_margin5_ok = best_margin5;
        rec->best_first_line_candidate_margin8_ok = best_margin8;
        rec->best_first_line_candidate_margin10_ok = best_margin10;
        rec->best_first_line_candidate_selected_gate_a_ok = selected_policy_a;
        rec->best_first_line_candidate_selected_gate_b_ok = selected_policy_b;
        if ( ! rec->best_first_line_candidate_breaks_first_line ) { rec->best_first_line_candidate_failed_gates.push_back( "breaks_first_line" ); }
        if ( ! rec->best_first_line_candidate_gain3_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "gain3" ); }
        if ( ! rec->best_first_line_candidate_gain5_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "gain5" ); }
        if ( ! rec->best_first_line_candidate_center_half_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "center_half" ); }
        if ( ! rec->best_first_line_candidate_safe_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "safe" ); }
        if ( ! rec->best_first_line_candidate_onside_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "onside" ); }
        if ( ! rec->best_first_line_candidate_mark_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "mark_ok" ); }
        if ( ! rec->best_first_line_candidate_margin5_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "margin5" ); }
        if ( ! rec->best_first_line_candidate_margin8_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "margin8" ); }
        if ( ! rec->best_first_line_candidate_margin10_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "margin10" ); }
        if ( ! rec->best_first_line_candidate_selected_gate_a_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "selected_gate_a" ); }
        if ( ! rec->best_first_line_candidate_selected_gate_b_ok ) { rec->best_first_line_candidate_failed_gates.push_back( "selected_gate_b" ); }
        if ( best_first_line_diag.danger_eval > 0 ) { rec->best_first_line_candidate_failed_safety_reasons.push_back( "danger_eval" ); }
        if ( ! rec->best_first_line_candidate_mark_ok ) { rec->best_first_line_candidate_failed_safety_reasons.push_back( "receiver_marking" ); }
        if ( ! rec->best_first_line_candidate_intercept_ok ) { rec->best_first_line_candidate_failed_safety_reasons.push_back( "intercept" ); }
        if ( ! rec->best_first_line_candidate_congestion_ok ) { rec->best_first_line_candidate_failed_safety_reasons.push_back( "congestion" ); }
        if ( rec->best_first_line_candidate_intercept_reason
             && rec->best_first_line_candidate_intercept_reason[0] != '\0' )
        {
            rec->best_first_line_candidate_failed_safety_reasons.push_back(
                rec->best_first_line_candidate_intercept_reason );
        }
    }
    if ( best_safe_first_line_candidate )
    {
        rec->best_safe_first_line_candidate_valid = true;
        rec->best_safe_first_line_candidate_receiver_unum
            = best_safe_first_line_diag.receiver_unum;
        rec->best_safe_first_line_candidate_pass_type
            = best_safe_first_line_diag.pass_type;
        rec->best_safe_first_line_candidate_receiver_lane
            = best_safe_first_line_diag.lane;
        rec->best_safe_first_line_candidate_target
            = best_safe_first_line_diag.target;
        rec->best_safe_first_line_candidate_score
            = best_safe_first_line_candidate->evaluation;
        rec->best_safe_first_line_candidate_score_gap
            = best_safe_first_line_candidate->evaluation - selected_eval;
        rec->best_safe_first_line_candidate_target_x_gain
            = best_safe_first_line_diag.target_x_gain;
        rec->best_safe_first_line_candidate_normalized_intercept_margin
            = best_safe_first_line_diag.generator_opp_minus_ball_step;
        rec->best_safe_first_line_candidate_normalized_intercept_reason
            = best_safe_first_line_diag.safe_with_noise_reason;
    }

    {
        const int top_n
            = std::max( 1, Setting::i()->mGameAnalysis->mGameAnalysisTopNCandidates );
        std::vector< const ActionChainFirstStepCandidate * > pass_rows;
        pass_rows.reserve( first_step_candidates.size() );
        for ( std::vector< ActionChainFirstStepCandidate >::const_iterator
                  it = first_step_candidates.begin();
              it != first_step_candidates.end();
              ++it )
        {
            if ( it->pair.action().category() == CooperativeAction::Pass )
            {
                pass_rows.push_back( &(*it) );
            }
        }
        std::sort( pass_rows.begin(), pass_rows.end(),
                   []( const ActionChainFirstStepCandidate * a,
                       const ActionChainFirstStepCandidate * b )
                   {
                       return a->evaluation > b->evaluation;
                   } );
        const int limit = std::min( top_n, static_cast< int >( pass_rows.size() ) );
        rec->logged_top_n_pass_count = limit;
        if ( rec->near_miss.valid )
        {
            bool in_top_n = false;
            for ( int i = 0; i < limit; ++i )
            {
                const CooperativeAction & act = pass_rows[i]->pair.action();
                if ( act.targetPlayerUnum() == rec->near_miss.receiver_unum
                     && act.targetPoint().dist( rec->near_miss.target ) < 0.25 )
                {
                    in_top_n = true;
                    break;
                }
            }
            if ( ! in_top_n )
            {
                rec->near_miss.rejection_reasons_v1.push_back( "not_in_top_candidates" );
                rec->near_miss.rejection_reasons_v2.push_back( "not_in_top_candidates" );
            }
        }
    }

    if ( carrier_pos.x < setting->mLineBreakPassPreferenceMinCarrierX )
    {
        rec->skip_reason = "deep_defensive_carrier";
        return;
    }

    if ( ! selectedActionNeedsLineBreakPreference( selected, carrier_pos ) )
    {
        rec->skip_reason = "selected_already_progressive";
        return;
    }

    if ( selected.danger() > 0 || ! selected.safeWithNoise() )
    {
        rec->skip_reason = "selected_unsafe_or_danger";
        return;
    }

    rec->would_apply_v2_raw = ( best_replacement_v2 != 0 );
    rec->would_apply_v2_filtered_margin_5
        = rec->pass_v2_fully_eligible_margin_5_count > 0;
    rec->would_apply_v2_filtered_margin_8
        = rec->pass_v2_fully_eligible_margin_8_count > 0;
    rec->would_apply_v2_filtered_margin_10
        = rec->pass_v2_fully_eligible_margin_10_count > 0;

    if ( ! best_replacement_v1 )
    {
        rec->skip_reason = rec->eligible_candidate_existed
            ? "score_margin"
            : "no_eligible_candidate";
        return;
    }

    const CooperativeAction & replacement = best_replacement_v1->pair.action();
    if ( replacement.danger() > 0 )
    {
        rec->eligible_candidate_existed = true;
        rec->skip_reason = "replacement_high_danger";
        return;
    }

    rec->would_apply_v1 = true;
    rec->replacement_receiver = replacement.targetPlayerUnum();
    rec->replacement_target = replacement.targetPoint();
    rec->replacement_lane
        = gameAnalysisAttackLaneFromPos( rec->replacement_target );
    rec->replacement_score = best_replacement_v1->evaluation;
    rec->score_gap = rec->replacement_score - rec->original_score;
    rec->target_x_gain = best_target_x_gain_v1;
    rec->breaks_line = best_breaks_line_v1;
    rec->receiver_mark_dist = best_receiver_mark_dist_v1;
    rec->danger_eval = replacement.danger();

    const bool apply_change
        = rec->line_break_pass_preference_enabled
        && ! rec->line_break_pass_preference_dry_run;

    if ( apply_change )
    {
        chain.front() = best_replacement_v1->pair;
        if ( selected_score )
        {
            *selected_score = best_replacement_v1->evaluation;
        }
        rec->line_break_pass_preference_applied = true;
        rec->skip_reason = "";
    }
    else
    {
        rec->skip_reason = rec->line_break_pass_preference_dry_run
            ? "dry_run"
            : "preference_disabled";
    }
}

void
ActionChainGraph::calculateResult( const PlayerAgent* agent)
{
    const WorldModel &wm = OffensiveDataExtractor::i().option.output_worldMode == FULLSTATE ? agent->fullstateWorld() : agent->world();
    debugPrintCurrentState( wm );

    #if (defined DEBUG_PROFILE) || (defined ACTION_CHAIN_LOAD_DEBUG)
    Timer timer;
    #endif

    unsigned long n_evaluated = 0;
    M_chain_count = 0;
    M_best_chain_count = 0;
    M_raw_original_chain.clear();
    M_raw_best_chain.clear();
    M_central_raw_tiebreak_enabled = false;
    M_central_raw_tiebreak_applied = false;
    M_central_raw_tiebreak_score_margin = 0.0;
    M_raw_original_evaluation = -std::numeric_limits< double >::max();
    M_raw_best_evaluation = -std::numeric_limits< double >::max();
    M_final_choice_reason = "";

    //
    // best first
    //
    calculateResultBestFirstSearch( wm, &n_evaluated );
    #ifdef ACTION_CHAIN_DEBUG
    write_chain_log( ">>>>> best chain : ",
                     wm,
                     -1,
                     M_best_chain,
                     M_best_evaluation );
    write_chain_log( ">>>>> best chain one kick: ",
                     wm,
                     -1,
                     M_result_one_kick,
                     M_best_evaluation_one_kick );

    write_chain_log( ">>>>> best chain danger: ",
                     wm,
                     -1,
                     M_best_chain_danger,
                     M_best_evaluation_danger );
    write_chain_log( ">>>>> best chain danger one kick: ",
                     wm,
                     -1,
                     M_result_one_kick_danger,
                     M_best_evaluation_one_kick_danger );
    dlog.addText(Logger::ACTION_CHAIN, "----------------------------------");
    #endif
    const ChainActionSetting * chain_setting = Setting::i()->mChainAction;
    M_central_raw_tiebreak_enabled
        = ( chain_setting && chain_setting->mUseCentralLaneRawBestTieBreak );
    M_central_raw_tiebreak_score_margin
        = ( chain_setting ? chain_setting->mCentralLaneRawBestScoreMargin : 0.0 );

    bool best_chain_is_safe = false;
    if ( ! M_best_chain.empty() )
    {
        M_raw_original_chain = M_best_chain;
        M_raw_original_evaluation
            = first_step_candidate_score_or( M_first_step_candidates,
                                             M_best_chain.front().action(),
                                             M_best_evaluation );
        M_central_raw_tiebreak_applied
            = apply_central_lane_raw_best_tiebreak( M_best_chain,
                                                    M_first_step_candidates,
                                                    chain_setting,
                                                    &M_raw_best_evaluation );
        if ( ! M_central_raw_tiebreak_applied )
        {
            M_raw_best_evaluation = M_raw_original_evaluation;
        }
        M_raw_best_chain = M_best_chain;
    }
    else if ( ! M_best_chain_danger.empty() )
    {
        M_raw_original_chain = M_best_chain_danger;
        M_raw_original_evaluation
            = first_step_candidate_score_or( M_first_step_candidates,
                                             M_best_chain_danger.front().action(),
                                             M_best_evaluation_danger );
        M_central_raw_tiebreak_applied
            = apply_central_lane_raw_best_tiebreak( M_best_chain_danger,
                                                    M_first_step_candidates,
                                                    chain_setting,
                                                    &M_raw_best_evaluation );
        if ( ! M_central_raw_tiebreak_applied )
        {
            M_raw_best_evaluation = M_raw_original_evaluation;
        }
        M_raw_best_chain = M_best_chain_danger;
    }

    if ( ! M_best_chain.empty() )
    {
        applyPassTo9TrapRiskPenalty( wm,
                                     M_best_chain,
                                     M_first_step_candidates,
                                     chain_setting,
                                     &M_best_evaluation );
        M_raw_best_chain = M_best_chain;
        M_raw_best_evaluation
            = first_step_candidate_score_or( M_first_step_candidates,
                                             M_best_chain.front().action(),
                                             M_best_evaluation );
    }
    else if ( ! M_best_chain_danger.empty() )
    {
        applyPassTo9TrapRiskPenalty( wm,
                                     M_best_chain_danger,
                                     M_first_step_candidates,
                                     chain_setting,
                                     &M_best_evaluation_danger );
        M_raw_best_chain = M_best_chain_danger;
        M_raw_best_evaluation
            = first_step_candidate_score_or( M_first_step_candidates,
                                             M_best_chain_danger.front().action(),
                                             M_best_evaluation_danger );
    }

    if ( M_best_chain.empty() )
    {
        #ifdef ACTION_CHAIN_DEBUG
        dlog.addText(Logger::ACTION_CHAIN, ">>>> best safe chain is empty");
        #endif
        if( M_best_chain_danger.empty()){
            M_final_choice_reason = "hold_no_best_chain";
            #ifdef ACTION_CHAIN_DEBUG
            dlog.addText(Logger::ACTION_CHAIN, ">>>> best danger chain is empty and hold > add hold");
            #endif
            add_hold_to_result(wm);
        }else if(wm.interceptTable().opponentStep() > 3 && wm.gameMode().type() != GameMode::PlayOn && !wm.gameMode().isPenaltyKickMode()){
            M_final_choice_reason = "hold_non_playon_opp_not_near";
            #ifdef ACTION_CHAIN_DEBUG
            dlog.addText(Logger::ACTION_CHAIN, ">>>> opp is not near and hold  > add hold");
            #endif
            add_hold_to_result(wm);
        }
        else{
            M_final_choice_reason = "choose_better_from_danger";
            #ifdef ACTION_CHAIN_DEBUG
            dlog.addText(Logger::ACTION_CHAIN, ">>>> best danger is best > add danger to results > choose better");
            #endif
            add_nosafe_to_result();
            if(!choose_better_action()){
                M_final_choice_reason = "hold_after_danger_no_better";
                #ifdef ACTION_CHAIN_DEBUG
                dlog.addText(Logger::ACTION_CHAIN, ">>>> cant select best danger and hold > add hold");
                #endif
                add_hold_to_result(wm);
            }
        }
    }
    else{
        M_final_choice_reason = "choose_better_from_safe";
        #ifdef ACTION_CHAIN_DEBUG
        dlog.addText(Logger::ACTION_CHAIN, ">>>> select best from safe > choose better action");
        #endif
        choose_better_action();
        best_chain_is_safe = true;
    }
    #ifdef ACTION_CHAIN_DEBUG
    dlog.addText(Logger::ACTION_CHAIN, "best kick count is : %d", M_best_chain[0].action().kickCount());
    if(wm.interceptTable().opponentStep() <= (wm.self().goalie() ? 6:3))
        dlog.addText(Logger::ACTION_CHAIN, "opp is near");
    if( M_best_chain[0].action().category() == CooperativeAction::Pass)
        dlog.addText(Logger::ACTION_CHAIN, "best is pass");
    if( std::string(M_best_chain[0].action().description()).compare("strictThrough") == 0)
        dlog.addText(Logger::ACTION_CHAIN, "best is th pass");
    if(M_best_chain[0].action().kickCount() > 1)
        dlog.addText(Logger::ACTION_CHAIN, "kickcount is >1");
    #endif

//    ActionStatePair *first_layer = M_best_chain.begin().base();
//    DataExtractor::i().update(agent, first_layer);
    if (!M_best_chain_pass.empty() && OffensiveDataExtractor::active){
        ActionStatePair *first_layer = M_best_chain_pass.begin().base();
        OffensiveDataExtractorV1::i().update(agent, first_layer->action());
    }


    if(wm.interceptTable().opponentStep() <= (wm.self().goalie() ? 6:3)
            && M_best_chain[0].action().category() == CooperativeAction::Pass
            && std::string(M_best_chain[0].action().description()).compare("strictThrough") != 0
            && M_best_chain[0].action().kickCount() > 1)
    {
        #ifdef ACTION_CHAIN_DEBUG
        dlog.addText(Logger::ACTION_CHAIN, "want to one kick pass");
        #endif
        if(best_chain_is_safe){
            if(!M_result_one_kick.empty()){
                M_final_choice_reason = "one_kick_safe_override";
                #ifdef ACTION_CHAIN_DEBUG
                dlog.addText(Logger::ACTION_CHAIN, "have safe one kick chain and add to best");
                #endif
                add_onekick_to_result();
                choose_better_action(true);
            }else if(!M_result_one_kick_danger.empty()){
                M_final_choice_reason = "one_kick_danger_override";
                #ifdef ACTION_CHAIN_DEBUG
                dlog.addText(Logger::ACTION_CHAIN, "have not safe one kick chain and add onekick danger to best");
                #endif
                add_onekick_nosafe_to_result();
                choose_better_action(true);
            }
        }else{
            if(!M_result_one_kick_danger.empty()){
                M_final_choice_reason = "one_kick_danger_from_unsafe";
                #ifdef ACTION_CHAIN_DEBUG
                dlog.addText(Logger::ACTION_CHAIN, "best is not safe and select danger one kick pass");
                #endif
                add_onekick_nosafe_to_result();
                choose_better_action(true);
            }
        }
    }

    if ( ! M_best_chain.empty() )
    {
        applyP9WingTrapDribblePenalty( wm,
                                       M_best_chain,
                                       M_first_step_candidates,
                                       chain_setting,
                                       &M_best_evaluation,
                                       &M_final_choice_reason );
    }
    else if ( ! M_best_chain_danger.empty() )
    {
        applyP9WingTrapDribblePenalty( wm,
                                       M_best_chain_danger,
                                       M_first_step_candidates,
                                       chain_setting,
                                       &M_best_evaluation_danger,
                                       &M_final_choice_reason );
    }

    gameAnalysisLogP9ExplicitWingCutInFromGraph( wm, *this );

    if ( ! M_best_chain.empty() )
    {
        const OffensiveMoveSetting * offensive_setting = Setting::i()->mOffensiveMove;
        if ( offensive_setting && offensive_setting->mUseP9U10WingEscapePreference )
        {
            applyP9U10WingEscapePreference( wm,
                                            M_best_chain,
                                            M_first_step_candidates,
                                            offensive_setting,
                                            &M_best_evaluation,
                                            &M_final_choice_reason );
        }
    }

    M_line_break_pass_preference
        = GameAnalysisDecisionLog::LineBreakPassPreferenceRecord();
    const bool line_break_diag_active
        = chain_setting
        && ( chain_setting->mUseLineBreakPassPreference
             || chain_setting->mLineBreakPassPreferenceDryRun );
    const bool progressive_bonus_active
        = chain_setting
        && chain_setting->mUseProgressivePassTierBonus;
    if ( ! M_best_chain.empty() && progressive_bonus_active )
    {
        apply_progressive_pass_tier_bonus( wm,
                                           M_best_chain,
                                           M_first_step_candidates,
                                           chain_setting,
                                           &M_best_evaluation,
                                           &M_line_break_pass_preference );
        if ( M_line_break_pass_preference.bonus_changed_selection )
        {
            M_final_choice_reason = "progressive_pass_tier_bonus";
        }
    }
    if ( ! M_best_chain.empty() && line_break_diag_active )
    {
        apply_line_break_pass_preference( wm,
                                          M_best_chain,
                                          M_first_step_candidates,
                                          chain_setting,
                                          &M_best_evaluation,
                                          &M_line_break_pass_preference );
        if ( M_line_break_pass_preference.line_break_pass_preference_applied )
        {
            M_final_choice_reason = "line_break_pass_preference";
        }
    }
    else if ( line_break_diag_active )
    {
        M_line_break_pass_preference.line_break_pass_preference_dry_run
            = chain_setting->mLineBreakPassPreferenceDryRun;
        M_line_break_pass_preference.line_break_pass_preference_enabled
            = chain_setting->mUseLineBreakPassPreference;
        M_line_break_pass_preference.skip_reason = "empty_chain";
    }

    M_center_inside_selection_preference = CenterInsideSelectionPreferenceState();
    const Setting * global_setting = Setting::i();
    const bool center_inside_active
        = chain_setting
        && ( chain_setting->mUseCenterInsideSelectionPreference
             || ( global_setting
                  && global_setting->mGameAnalysis
                  && global_setting->mGameAnalysis->mEnableGameAnalysisLog ) );
    if ( ! M_best_chain.empty() && center_inside_active )
    {
        applyCenterInsideSelectionPreference( wm,
                                              M_best_chain,
                                              M_first_step_candidates,
                                              chain_setting,
                                              M_danger_evaluation_enabled,
                                              &M_best_evaluation,
                                              &M_final_choice_reason,
                                              &M_center_inside_selection_preference );
    }

    #ifdef ACTION_CHAIN_DEBUG
    write_chain_log( ">>>>> best chain: ",
                     wm,
                     M_best_chain_count,
                     M_best_chain,
                     M_best_evaluation );
    #endif

    #if (defined DEBUG_PROFILE) || (defined ACTION_CHAIN_LOAD_DEBUG)
    const double msec = timer.elapsedReal();
    #ifdef DEBUG_PROFILE
    dlog.addText( Logger::ACTION_CHAIN,
                  __FILE__": PROFILE size=%d elapsed %f [ms]",
                  M_chain_count,
                  msec );
    #endif
    #ifdef ACTION_CHAIN_LOAD_DEBUG
    std::fprintf( stderr,
                  "# recursive search: %2d [%ld] % 10lf msec, n=%4lu, average=% 10lf\n",
                  wm.self().unum(),
                  wm.time().cycle(),
                  msec,
                  n_evaluated,
                  ( n_evaluated == 0 ? 0.0 : msec / n_evaluated ) );
    #endif
    #endif

    #ifdef DEBUG_PAINT_EVALUATED_POINTS
    if ( ! S_evaluated_points.empty() )
    {
        double min_eval = +std::numeric_limits< double >::max();
        double max_eval = -std::numeric_limits< double >::max();
        for ( auto & it: S_evaluated_points)
        {
            if ( min_eval > it.eval ) min_eval = it.eval;
            if ( max_eval < it.eval ) max_eval = it.eval;
        }

        if ( std::fabs( min_eval - max_eval ) < 1.0e-5 )
        {
            max_eval = min_eval + 1.0e-5;
        }

        for ( auto & it: S_evaluated_points)
        {
            debug_paint_evaluate_color( it.target, it.eval, it.index, min_eval, max_eval);
        }
    }
    #endif

    gameAnalysisEnsureChainShootTraceLogged( wm, *this );
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ActionChainGraph::calculateResultChain( const WorldModel & wm,
                                        unsigned long * n_evaluated )
{
    M_best_chain.clear();
    M_best_evaluation = -std::numeric_limits< double >::max();

    const PredictState current_state( wm );

    std::vector< ActionStatePair > empty_path;
    double evaluation;

    doSearch( wm, current_state, empty_path,
              &M_best_chain, &evaluation, n_evaluated,
              M_max_chain_length,
              M_max_evaluate_limit );

    M_best_evaluation = evaluation;
}

/*-------------------------------------------------------------------*/
/*!

 */
bool
ActionChainGraph::doSearch( const WorldModel & wm,
                            const PredictState & state,
                            const std::vector< ActionStatePair > & path,
                            std::vector< ActionStatePair > * result,
                            double * result_evaluation,
                            unsigned long * n_evaluated,
                            unsigned long max_chain_length,
                            long max_evaluate_limit )
{
    if ( path.size() > max_chain_length )
    {
        return false;
    }


    //
    // check evaluation limit
    //
    if ( max_evaluate_limit != -1
         && *n_evaluated >= static_cast< unsigned int >( max_evaluate_limit ) )
    {
        dlog.addText( Logger::ACTION_CHAIN,
                      "cut by max evaluate limit %d", *n_evaluated );
#if 0
#if defined( ACTION_CHAIN_DEBUG ) || defined( ACTION_CHAIN_LOAD_DEBUG )
        std::cerr << "Max evaluate limit " << max_evaluate_limit
                  << " exceeded" << std::endl;
#endif
#endif
        return false;
    }


    //
    // check current state
    //
    std::vector< ActionStatePair > best_path = path;
    double max_ev = (*M_evaluator)( state,wm, path );
#ifdef DO_MONTECARLO_SEARCH
    double eval_sum = 0;
    long n_eval = 0;
#endif

    ++M_chain_count;
#ifdef ACTION_CHAIN_DEBUG
    write_chain_log( wm, M_chain_count, path, max_ev );
#endif
#ifdef DEBUG_PAINT_EVALUATED_POINTS
    S_evaluated_points.push_back( SimpleActionValue(state.ball().pos(), max_ev,  -1) );
#endif
    ++ (*n_evaluated);


    //
    // generate candidates
    //
    std::vector< ActionStatePair > candidates;
    if ( path.empty()
         || ! ( *( path.rbegin() ) ).action().isFinalAction() )
    {
        M_action_generator->generate( &candidates, state, wm, path );
    }


    //
    // test each candidate
    //
    for ( std::vector< ActionStatePair >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        std::vector< ActionStatePair > new_path = path;
        std::vector< ActionStatePair > candidate_result;

        new_path.push_back( *it );

        double ev;
        const bool exist = doSearch( wm,
                                     (*it).state(),
                                     new_path,
                                     &candidate_result,
                                     &ev,
                                     n_evaluated,
                                     max_chain_length,
                                     max_evaluate_limit );
        if ( ! exist )
        {
            continue;
        }
#ifdef ACTION_CHAIN_DEBUG
        write_chain_log( wm, M_chain_count, candidate_result, ev );
#endif
#ifdef DEBUG_PAINT_EVALUATED_POINTS
        S_evaluated_points.push_back( SimpleActionValue(it->state().ball().pos(), ev, it->action().index() ) );
#endif
        if ( ev > max_ev )
        {
            max_ev = ev;
            best_path = candidate_result;
        }

#ifdef DO_MONTECARLO_SEARCH
        eval_sum += ev;
        ++n_eval;
#endif
    }

    *result = best_path;
#ifdef DO_MONTECARLO_SEARCH
    if ( n_eval == 0 )
    {
        *result_evaluation = max_ev;
    }
    else
    {
        *result_evaluation = eval_sum / n_eval;
    }
#else
    *result_evaluation = max_ev;
#endif

    return true;
}

class ChainComparator
{
public:
    bool operator()( const std::pair< std::vector< ActionStatePair >,
                     double > & a,
                     const std::pair< std::vector< ActionStatePair >,
                     double > & b )
    {
        return ( a.second < b.second );
    }
};

/*-------------------------------------------------------------------*/
/*!

 */
double opp_min_dist(const WorldModel & wm, Vector2D point){
    double min = 100;
    for(int i = 1; i<=11; i++){
        const AbstractPlayerObject * opp = wm.theirPlayer(i);
        if(opp!=NULL && opp->unum()>0 && !opp->goalie()){
            double dist = opp->pos().dist(point);
            if(dist < min)
                min = dist;
        }
    }
    return min;
}
double calc_danger_eval_for_target(const WorldModel & wm,Vector2D target,int spend){
    //	return 0;
    int our_score = ( wm.ourSide() == LEFT
                      ? wm.gameMode().scoreLeft()
                      : wm.gameMode().scoreRight() );
    int opp_score = ( wm.ourSide() == LEFT
                      ? wm.gameMode().scoreRight()
                      : wm.gameMode().scoreLeft() );
    double value[16] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
//    double def[16] = { 50, 40, 35, 20, 18, 16, 10, 5, 4, 3, 0, 0, 0, 0, 0, 0 };
//    double cen[16] = { 50, 40, 35, 15, 5, 4, 3, 2, 1, 0, 0, 0, 0, 0, 0, 0 };
//    double cen_gld[16] = { 50, 40, 35, 30, 15, 4, 3, 2, 1, 0, 0, 0, 0, 0, 0, 0 };
//    double forw_out_[16] = { 10, 8, 5, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 };
//    double forw_pen_[16] = { 20, 10, 8, 5, 3, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0 };
//    double forw_pen_helios[16] = { 10, 7, 5, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 };
//    double forw_pen_oxsy[16] = { 30, 25, 20, 15, 12, 10, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0 };
    for(int i = 0;i < 15; i++){
        if(wm.ball().pos().x < -20){
            value[i] = Setting::i()->mChainAction->mDangerEvalBack[i];
        }else if(wm.ball().pos().x < 20){
            value[i] = Setting::i()->mChainAction->mDangerEvalMid[i];
        }else if(target.x > 35 && target.absY() < 15){
            value[i] = Setting::i()->mChainAction->mDangerEvalPenalty[i];
        }else {
            value[i] = Setting::i()->mChainAction->mDangerEvalForward[i];
//            if (FieldAnalyzer::isOxsy(wm) ||
//                FieldAnalyzer::isAlice(wm) ||
//                FieldAnalyzer::isYushan(wm) ||
//                FieldAnalyzer::isJyo(wm))
//            {
//                aray[i] = forw_pen_oxsy[i];
//            }
//            else if (FieldAnalyzer::isHelius(wm)){
//                aray[i] = forw_pen_helios[i];
//            }
//            else{
//                aray[i] = forw_pen_oxsy[i];
//            }
        }
    }
    double dist_opp_target = opp_min_dist(wm,target) /*- spend*/;
    if(dist_opp_target>10)
        dist_opp_target = 10;
    double d = value[(int)dist_opp_target];;
    if(target.x > 45 && target.absY() < 10)
        d/=5.0;
    return d;
}
double calc_danger_eval_for_bhv(const WorldModel & wm,ActionStatePair bhv){
    Vector2D bhv_target = bhv.M_action->targetPoint();
    return calc_danger_eval_for_target(wm,bhv_target,bhv.M_action->targetPoint().dist(wm.ourPlayer(bhv.M_action->targetPlayerUnum())->pos()));

}
double calc_danger_eval_for_chain(const WorldModel & wm,std::vector< ActionStatePair > series){
    //	return 0;
    int chain_size = series.size();
    double max_danger_eval = 0;
    for(int i = 0;i <chain_size;i++){
        ActionStatePair bhv = series[i];
        double danger_eval = calc_danger_eval_for_bhv(wm,bhv);
        if(danger_eval > max_danger_eval)
            max_danger_eval = danger_eval;
    }
    if(wm.theirTeamName().compare("ae2")==0||wm.theirTeamName().compare("FURY")==0||wm.theirTeamName().compare("PersianGulf2017"))
        max_danger_eval/=3.0;
    return max_danger_eval;
}
bool ActionChainGraph::is_anti_offense(const WorldModel & wm){
    std::vector<double> oppx;
    for(int i=1; i <= 11; i++){
        const AbstractPlayerObject * opp = wm.theirPlayer(i);
        if(opp == NULL || opp->unum() < 1)
            continue;
        oppx.push_back(opp->pos().x);
    }
    int size = oppx.size();
    for(int i=0; i<size;i++){
        for(int j=i;j<size; j++){
            if(oppx[i] > oppx[j]){
                double tmp = oppx[i];
                oppx[i] = oppx[j];
                oppx[j] = tmp;
            }
        }
    }
    int number_in_off = std::min(6,size);
    double sum_x = 0;
    for(int i = 0;i<number_in_off;i++){
        sum_x += oppx[i];
    }
    if (number_in_off == 0)
        return false;
    double avg_x = sum_x / (double)number_in_off;
    Vector2D ball_pos = wm.ball().pos();
    if(avg_x < ball_pos.x - 25)
        return true;
    return false;
}
void
ActionChainGraph::calculateResultBestFirstSearch( const WorldModel & wm,
                                                  unsigned long * n_evaluated )

{
    //
    // initialize
    //
    M_best_chain.clear();
    M_best_evaluation = -std::numeric_limits< double >::max();
    M_best_evaluation_pass = -std::numeric_limits< double >::max();
    M_best_chain_pass.clear();
    M_first_step_candidates.clear();
    *(n_evaluated) = 0;

    gameAnalysisResetChainShootTrace( wm );
    gameAnalysisResetBlockedWingInsideDribbleSelectionTrace( wm );
    gameAnalysisMaybeFlushChainShootPlanFollowupLostKickable( wm );
    ChainPlannedSecondStepShoot::onNonKickableCycle( wm );

    bool use_danger_eval = true;
    if(wm.self().isKickable())
        if(is_anti_offense(wm))
            use_danger_eval = false;
    M_danger_evaluation_enabled = use_danger_eval;
    //
    // create priority queue
    //
    std::priority_queue< std::pair< std::vector< ActionStatePair >, double >,
            std::vector< std::pair< std::vector< ActionStatePair >, double > >,
            ChainComparator > queue;


    //
    // check current state
    //
    const PredictState current_state( wm );
    const std::vector< ActionStatePair > empty_path;

    double current_evaluation = (*M_evaluator)(current_state,wm, empty_path);
    if(wm.countOpponentsIn(Circle2D(wm.ball().pos(),2.0),3,true) > 0)
        current_evaluation -= 20;
    double danger_eval = calc_danger_eval_for_target(wm,current_state.ball().pos(),0);

    if(use_danger_eval)
        current_evaluation -= danger_eval;

    if(wm.gameMode().type()!=GameMode::PlayOn)
        current_evaluation -= 100;
    ++M_chain_count;
    ++(*n_evaluated);
    #ifdef ACTION_CHAIN_DEBUG
    write_chain_log( wm, M_chain_count, empty_path, current_evaluation );
    #endif
    #ifdef DEBUG_PAINT_EVALUATED_POINTS
    S_evaluated_points.push_back( SimpleActionValue( current_state.ball().pos(), current_evaluation, -1 ) );
    #endif
    M_best_chain = empty_path;
    M_best_chain_danger = empty_path;
    M_best_chain_pass = empty_path;

    M_best_evaluation = current_evaluation;
    M_best_evaluation_danger = -1000;
    M_best_evaluation_one_kick = -1000;
    M_best_evaluation_one_kick_danger = -1000;
    M_best_evaluation_pass = -1000;

    queue.push( std::pair< std::vector< ActionStatePair >, double >
                ( empty_path, current_evaluation ) );

    //
    // main loop
    //
    if(wm.interceptTable().firstTeammate()!=NULL)
        if(wm.interceptTable().teammateStep() < wm.interceptTable().selfStep()
                || wm.interceptTable().selfStep() > 2)
        {
            gameAnalysisEnsureChainShootTraceLogged( wm, *this );
            return;
        }
    int opp_min = wm.interceptTable().opponentStep();
    for(;;)
    {
        //
        // pick up most valuable action chain
        //
        if ( queue.empty() )
        {
            break;
        }

        const double series_queue_score = queue.top().second;
        std::vector< ActionStatePair > series = queue.top().first;
        queue.pop();

        //
        // get state candidates
        //
        const PredictState * state;
        if ( series.empty() )
        {
            state = &current_state;
        }
        else
        {
            state = &((*(series.rbegin())).state());
        }

        //
        // generate action candidates
        //
        std::vector< ActionStatePair > candidates;
        if ( series.size() < M_max_chain_length
             && ( series.empty()
                  || ! ( *( series.rbegin() ) ).action().isFinalAction() ) )
        {
            //            if(!series.empty() && series.front().action().category() == CooperativeAction::Dribble){}
            //            else
            M_action_generator->generate( &candidates, *state, wm, series );
            if ( series.empty() && wm.self().isKickable() )
            {
                appendP9ExplicitWingCutInCandidates( wm,
                                                     *state,
                                                     candidates,
                                                     series,
                                                     Setting::i()->mChainAction );
            }
            if ( series.empty() && wm.self().isKickable() )
            {
                gameAnalysisRecordChainShootFirstStepGenerate( wm,
                                                               *state,
                                                               candidates,
                                                               series );
            }
            else if ( series.size() == 1 && wm.self().isKickable() )
            {
                gameAnalysisRecordChainShootSecondStepGenerate( wm,
                                                                *state,
                                                                candidates,
                                                                series,
                                                                series_queue_score );
            }
            #ifdef ACTION_CHAIN_DEBUG
            dlog.addText( Logger::ACTION_CHAIN,
                          ">>>> generate (%s[%d]) candidate_size=%d <<<<<",
                          ( series.empty() ? "empty" : series.rbegin()->action().description() ),
                          ( series.empty() ? -1 : series.rbegin()->action().index() ),
                          candidates.size() );
            #endif
        }


        //
        // evaluate each candidate and push to priority queue
        //
        for ( std::vector< ActionStatePair >::const_iterator it = candidates.begin();
              it != candidates.end();
              ++ it )
        {
            ++M_chain_count;
            std::vector< ActionStatePair > candidate_series = series;
            candidate_series.push_back( *it );
            double ev = (*M_evaluator)( (*it).state(),wm, candidate_series );
            const double score_before_centrality = ev;
            bool centrality_reward_enabled = false;
            bool centrality_reward_applied = false;
            double candidate_abs_y = -1.0;
            double candidate_x = -1.0e10;
            double centrality_reward = 0.0;
            bool approach_central_lane_reward_enabled = false;
            bool approach_central_lane_reward_applied = false;
            double approach_central_lane_reward = 0.0;
            double self_x = wm.self().pos().x;
            if ( candidate_series.size() == 1 )
            {
                centrality_reward
                    = compute_centrality_reward( *it,
                                                 wm,
                                                 Setting::i()->mChainAction,
                                                 &centrality_reward_enabled,
                                                 &centrality_reward_applied,
                                                 &candidate_abs_y,
                                                 &candidate_x );
            }
            ev += centrality_reward;
            const double score_after_centrality = ev;
            const double score_before_approach_central_reward = ev;
            if ( candidate_series.size() == 1 )
            {
                approach_central_lane_reward
                    = compute_approach_central_lane_reward(
                        *it,
                        wm,
                        Setting::i()->mChainAction,
                        &approach_central_lane_reward_enabled,
                        &approach_central_lane_reward_applied,
                        &candidate_abs_y,
                        &candidate_x,
                        &self_x );
            }
            ev += approach_central_lane_reward;
            const double score_after_approach_central_reward = ev;
            #ifdef ACTION_CHAIN_DEBUG
            write_chain_log( wm, M_chain_count, candidate_series, ev );
            dlog.addText(Logger::ACTION_CHAIN, "__  ev:%.1f", ev);
            #endif

            bool opp_can_intercept_before_kick = false;
            bool opp_can_intercept_before_kick_maybe = false;
            if(candidate_series.size() >= 1){
                int kick_step = candidate_series[0].action().kickCount();
                if(opp_min < kick_step)
                    opp_can_intercept_before_kick = true;
                else if( opp_min <= kick_step)
                    opp_can_intercept_before_kick_maybe = true;
            }

            if(wm.self().unum() == 8 || wm.self().unum() == 4 || wm.self().unum() == 10){
                if(wm.ball().pos().x > 0 && wm.ball().pos().y > 15){
                    if(candidate_series.front().action().targetPoint().y < 15){
                        ev += 20;
                        #ifdef ACTION_CHAIN_DEBUG
                        dlog.addText(Logger::ACTION_CHAIN, "__  ev:%.1f ball to up", ev);
                        #endif
                    }

                }
            }
            if(wm.opponentsFromBall().size() > 0){
                if(wm.opponentsFromBall().front()->distFromBall() < 2.5){
                    if(candidate_series.front().action().kickCount() > 1){
                        if(candidate_series.front().action().description() != "strictThrough"){
                            ev -= 15;
                            #ifdef ACTION_CHAIN_DEBUG
                            dlog.addText(Logger::ACTION_CHAIN, "__  ev:%.1f kick count > opp cycle", ev);
                            #endif
                        }
                    }
                }
            }

            if(candidate_series.size() == 1 && candidate_series[0].action().category() == CooperativeAction::Pass){
                M_all_pass.push_back(candidate_series[0]);
            }
            else if(candidate_series.size() == 1 && candidate_series[0].action().category() == CooperativeAction::Dribble){
                M_all_dribble.push_back(candidate_series[0]);
            }
            if(!candidate_series[0].action().safeWithNoise() || candidate_series[0].action().danger() > 0){
                double danger_eval = calc_danger_eval_for_chain(wm,candidate_series);
                if(use_danger_eval)
                    ev -= danger_eval;

                double spend = candidate_series[candidate_series.size() - 1].state().spendTime();
                spend /= 10;
                ev -= spend;
                #ifdef ACTION_CHAIN_DEBUG
                if(!candidate_series[0].action().safeWithNoise())
                    dlog.addText(Logger::ACTION_CHAIN,"__  danger because safewith noise");
                else
                    dlog.addText(Logger::ACTION_CHAIN,"__  danger because danger=%d",candidate_series[0].action().danger());
                dlog.addText(Logger::ACTION_CHAIN,"__  danger eval:%.1f spend:%.1f ev:%.1f", danger_eval, spend, ev);
                #endif
                if ( ev > M_best_evaluation_danger )
                {
                    #ifdef ACTION_CHAIN_DEBUG
                    dlog.addText(Logger::ACTION_CHAIN, "__  is best danger");
                    #endif
                    M_best_chain_count = M_chain_count;
                    M_best_evaluation_danger = ev;
                    M_best_chain_danger = candidate_series;
                }
                if(candidate_series[0].action().kickCount() == 1 && candidate_series[0].action().category() == CooperativeAction::Pass){
                    if ( ev > M_best_evaluation_one_kick_danger )
                    {
                        #ifdef ACTION_CHAIN_DEBUG
                        dlog.addText(Logger::ACTION_CHAIN, "__  is best danger one kick pass");
                        #endif
                        M_best_chain_count = M_chain_count;
                        M_best_evaluation_one_kick_danger = ev;
                        M_result_one_kick_danger = candidate_series;
                    }
                }
            }else{
                double danger_eval = calc_danger_eval_for_chain(wm,candidate_series);
                if(use_danger_eval)
                    ev -= danger_eval;
                double spend = candidate_series[candidate_series.size() - 1].state().spendTime();
                spend /= 10;
                ev -= spend;
                double z_kick = 1.0;
                if(opp_can_intercept_before_kick)
                    z_kick *= 0.7;
                if(opp_can_intercept_before_kick_maybe)
                    z_kick *= 0.85;
                ev *= z_kick;
                #ifdef ACTION_CHAIN_DEBUG
                dlog.addText(Logger::ACTION_CHAIN,"__  danger eval:%.1f spend:%.1f zkick:%.1f ev:%.1f", danger_eval, spend, z_kick, ev);
                #endif
                if ( ev > M_best_evaluation )
                {
                    #ifdef ACTION_CHAIN_DEBUG
                    dlog.addText(Logger::ACTION_CHAIN, "__  is best");
                    #endif
                    M_best_chain_count = M_chain_count;
                    M_best_evaluation = ev;
                    M_best_chain = candidate_series;
                }
                if(candidate_series[0].action().kickCount() == 1 && candidate_series[0].action().category() == CooperativeAction::Pass){
                    if ( ev > M_best_evaluation_one_kick )
                    {
                        #ifdef ACTION_CHAIN_DEBUG
                        dlog.addText(Logger::ACTION_CHAIN, "__  is best best one kick pass");
                        #endif
                        M_best_chain_count = M_chain_count;
                        M_best_evaluation_one_kick = ev;
                        M_result_one_kick = candidate_series;
                    }
                }
            }
            if (candidate_series[0].action().category() == CooperativeAction::Pass){
                if (ev > M_best_evaluation_pass){
                    M_best_evaluation_pass = ev;
                    M_best_chain_pass = candidate_series;
                }
            }
            if ( candidate_series.size() == 1 )
            {
                M_first_step_candidates.push_back(
                    ActionChainFirstStepCandidate{ candidate_series[0],
                                                   ev,
                                                   centrality_reward_enabled,
                                                   centrality_reward_applied,
                                                   centrality_reward,
                                                   approach_central_lane_reward_enabled,
                                                   approach_central_lane_reward_applied,
                                                   approach_central_lane_reward,
                                                   self_x,
                                                   candidate_abs_y,
                                                   candidate_x,
                                                   score_before_centrality,
                                                   score_after_centrality,
                                                   score_before_approach_central_reward,
                                                   score_after_approach_central_reward } );
            }

            ++(*n_evaluated);

            bool can_enqueue = true;
            const char * prune_reason = "";
            if ( M_max_evaluate_limit != -1
                 && *n_evaluated >= static_cast< unsigned int >( M_max_evaluate_limit ) )
            {
                can_enqueue = false;
                prune_reason = "max_evaluate_limit";
            }
            else if ( ! SamplePlayer::canProcessMore() )
            {
                can_enqueue = false;
                prune_reason = "max_evaluation_time";
            }

            if ( wm.self().isKickable() )
            {
                const double trace_spend
                    = candidate_series.back().state().spendTime() / 10.0;
                double trace_z_kick = 1.0;
                if ( candidate_series[0].action().safeWithNoise()
                     && candidate_series[0].action().danger() <= 0 )
                {
                    if ( opp_can_intercept_before_kick )
                    {
                        trace_z_kick *= 0.7;
                    }
                    if ( opp_can_intercept_before_kick_maybe )
                    {
                        trace_z_kick *= 0.85;
                    }
                }
                const double trace_danger
                    = calc_danger_eval_for_chain( wm, candidate_series );
                gameAnalysisUpdateChainScoreSnapshot( wm,
                                                      candidate_series,
                                                      score_before_centrality,
                                                      centrality_reward,
                                                      approach_central_lane_reward,
                                                      trace_danger,
                                                      trace_spend,
                                                      trace_z_kick,
                                                      ev );
                gameAnalysisUpdateBlockedWingInsideDribbleSelectionTrace(
                    wm,
                    candidate_series,
                    ev,
                    can_enqueue,
                    prune_reason );
            }

            if ( candidate_series.size() == 2
                 && candidate_series[1].action().category() == CooperativeAction::Shoot
                 && wm.self().isKickable() )
            {
                gameAnalysisRecordChainShootTwoLinkChain( wm,
                                                        candidate_series,
                                                        ev,
                                                        can_enqueue,
                                                        prune_reason );
            }

            #ifdef DEBUG_PAINT_EVALUATED_POINTS
            S_evaluated_points.push_back( SimpleActionValue( it->state().ball().pos(), ev, it->action().index() ) );
            #endif


            if ( ! can_enqueue )
            {
                if ( wm.self().isKickable() )
                {
                    gameAnalysisMarkChainShootEvalLimitReached( wm );
                }
                #ifdef ACTION_CHAIN_DEBUG
                dlog.addText( Logger::ACTION_CHAIN,
                              "***** over max evaluation count/time *****" );
                #endif
                return;
            }
            queue.push( std::pair< std::vector< ActionStatePair >, double >
                        ( candidate_series, ev ) );
        }
    }
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ActionChainGraph::debugPrintCurrentState( const WorldModel & wm )
{

}

/*-------------------------------------------------------------------*/
/*!

 */
void
ActionChainGraph::debug_send_chain( PlayerAgent * agent,
                                    const std::vector< ActionStatePair > & path )
{
    const double DIRECT_PASS_DIST = 3.0;

    const PredictState current_state( OffensiveDataExtractor::i().option.output_worldMode == FULLSTATE ? agent->fullstateWorld() : agent->world() );

    for ( size_t i = 0; i < path.size(); ++i )
    {
        std::string action_string = "?";
        std::string target_string = "";

        const CooperativeAction & action = path[i].action();
        const PredictState * s0;
        const PredictState * s1;

        if ( i == 0 )
        {
            s0 = &current_state;
            s1 = &(path[0].state());
        }
        else
        {
            s0 = &(path[i - 1].state());
            s1 = &(path[i].state());
        }


        switch( action.category() )
        {
        case CooperativeAction::Hold:
        {
            action_string = "hold";
            break;
        }

        case CooperativeAction::Dribble:
        {
            action_string = "dribble";

            agent->debugClient().addLine( s0->ball().pos(), s1->ball().pos() );
            break;
        }


        case CooperativeAction::Pass:
        {
            action_string = "pass";

            std::stringstream buf;
            buf << action.targetPlayerUnum();
            target_string = buf.str();

            if ( i == 0
                 && s0->ballHolderUnum() == agent->world().self().unum() )
            {
                agent->debugClient().setTarget( action.targetPlayerUnum() );

                if ( s0->ourPlayer( action.targetPlayerUnum() )->pos().dist( s1->ball().pos() )
                     > DIRECT_PASS_DIST )
                {
                    agent->debugClient().addLine( s0->ball().pos(), s1->ball().pos() );
                }
            }
            else
            {
                agent->debugClient().addLine( s0->ball().pos(), s1->ball().pos() );
            }

            break;
        }

        case CooperativeAction::Shoot:
        {
            action_string = "shoot";

            agent->debugClient().addLine( s0->ball().pos(),
                                          Vector2D( ServerParam::i().pitchHalfLength(),
                                                    0.0 ) );

            break;
        }

        case CooperativeAction::Move:
        {
            action_string = "move";
            break;
        }
        default:
        {
            action_string = "?";

            break;
        }
        }

        if ( action.description() )
        {
            action_string += '|';
            action_string += action.description();
            if ( ! target_string.empty() )
            {
                action_string += ':';
                action_string += target_string;
            }
        }

        agent->debugClient().addMessage( "%s", action_string.c_str() );

        dlog.addText( Logger::ACTION_CHAIN,
                      "chain %d %s, time = %lu",
                      i, action_string.c_str(), s1->spendTime() );
    }
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ActionChainGraph::write_chain_log( const WorldModel & world,
                                   const int count,
                                   const std::vector< ActionStatePair > & path,
                                   const double & eval )
{
    write_chain_log( "", world, count, path, eval );
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ActionChainGraph::write_chain_log( const std::string & pre_log_message,
                                   const WorldModel & world,
                                   const int count,
                                   const std::vector< ActionStatePair > & path,
                                   const double & eval )
{
    if ( ! pre_log_message.empty() )
    {
        dlog.addText( Logger::ACTION_CHAIN, pre_log_message.c_str() );
    }

    if (count >= 0)
        dlog.addText( Logger::ACTION_CHAIN,
                      "%d: ",
                      count);

    const PredictState current_state( world );

    for ( size_t i = 0; i < path.size(); ++i )
    {
        const CooperativeAction & a = path[i].action();
        const PredictState * s0;
        const PredictState * s1;

        if ( i == 0 )
        {
            s0 = &current_state;
            s1 = &(path[0].state());
        }
        else
        {
            s0 = &(path[i - 1].state());
            s1 = &(path[i].state());
        }


        switch ( a.category() ) {
        case CooperativeAction::Hold:
        {
            dlog.addText( Logger::ACTION_CHAIN,
                          "__ %d: hold (%s) t=%d",
                          i, a.description(), s1->spendTime() );
            break;
        }

        case CooperativeAction::Dribble:
        {
            dlog.addText( Logger::ACTION_CHAIN,
                          "__ %d: dribble (%s[%d]) t=%d unum=%d target=(%.2f %.2f)",
                          i, a.description(), a.index(), s1->spendTime(),
                          s0->ballHolderUnum(),
                          a.targetPoint().x, a.targetPoint().y );
            break;
        }

        case CooperativeAction::Pass:
        {
            dlog.addText( Logger::ACTION_CHAIN,
                          "__ %d: pass (%s[%d]) t=%d from[%d](%.2f %.2f)-to[%d](%.2f %.2f)",
                          i, a.description(), a.index(), s1->spendTime(),
                          s0->ballHolderUnum(),
                          s0->ball().pos().x, s0->ball().pos().y,
                          s1->ballHolderUnum(),
                          a.targetPoint().x, a.targetPoint().y );
            break;
        }

        case CooperativeAction::Shoot:
        {
            dlog.addText( Logger::ACTION_CHAIN,
                          "__ %d: shoot (%s) t=%d unum=%d",
                          i, a.description(), s1->spendTime(),
                          s0->ballHolderUnum() );

            break;
        }

        case CooperativeAction::Move:
        {
            dlog.addText( Logger::ACTION_CHAIN,
                          "__ %d: move (%s)",
                          i, a.description(), s1->spendTime() );
            break;
        }

        default:
        {
            dlog.addText( Logger::ACTION_CHAIN,
                          "__ %d: ???? (%s)",
                          i, a.description(), s1->spendTime() );
            break;
        }
        }
    }
}

/*-------------------------------------------------------------------*/

bool
ActionChainGraph::bestChainContainsCategory( const CooperativeAction::ActionCategory category ) const
{
    for ( std::vector< ActionStatePair >::const_iterator it = M_best_chain.begin(),
            end = M_best_chain.end();
          it != end;
          ++it )
    {
        if ( it->action().category() == category )
        {
            return true;
        }
    }
    return false;
}
