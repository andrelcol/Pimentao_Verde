// -*-c++-*-

/*!
  \file action_chain_graph.h
  \brief cooperative action sequence searcher
 */

/*
 *Copyright:

 Copyright (C) Hiroki SHIMORA, Hidehisa AKIYAMA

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

/////////////////////////////////////////////////////////////////////

#ifndef RCSC_ACTION_CHAIN_GRAPH_H
#define RCSC_ACTION_CHAIN_GRAPH_H

#include "action_generator.h"
#include "field_evaluator.h"

#include <rcsc/geom/vector_2d.h>

#include <memory>

#include <vector>
#include <iostream>
#include <utility>

namespace rcsc {
class PlayerAgent;
class WorldModel;
}

class CooperativeAction;
class PredictState;

#include "cooperative_action.h"
#include "center_inside_selection_preference.h"
#include "../debug/game_analysis_decision_log.h"

class SimpleActionValue{
public:
    rcsc::Vector2D target;
    double eval;
    int index;
    SimpleActionValue(rcsc::Vector2D target_, double eval_, int index_=0){
        this->target = target_;
        this->eval = eval_;
        this->index = index_;
    }
};

struct ActionChainFirstStepCandidate {
    ActionStatePair pair;
    double evaluation;
    bool centrality_reward_enabled = false;
    bool centrality_reward_applied = false;
    double centrality_reward_value = 0.0;
    bool approach_central_lane_reward_enabled = false;
    bool approach_central_lane_reward_applied = false;
    double approach_central_lane_reward_value = 0.0;
    double self_x = -1.0e10;
    double candidate_abs_y = -1.0;
    double candidate_x = -1.0e10;
    double score_before_centrality = -1.0e10;
    double score_after_centrality = -1.0e10;
    double score_before_approach_central_reward = -1.0e10;
    double score_after_approach_central_reward = -1.0e10;
};

class ActionChainGraph {
public:

	typedef std::shared_ptr< ActionChainGraph > Ptr; //!< pointer type alias
	typedef std::shared_ptr< const ActionChainGraph > ConstPtr; //!< const pointer type alias

public:
    static size_t DEFAULT_MAX_CHAIN_LENGTH;
    static size_t DEFAULT_MAX_EVALUATE_LIMIT;

private:
	FieldEvaluator::ConstPtr M_evaluator;
	ActionGenerator::ConstPtr M_action_generator;

	int M_chain_count;
	int M_best_chain_count;

	unsigned long M_max_chain_length;
	long M_max_evaluate_limit;

	static std::vector< SimpleActionValue > S_evaluated_points;

private:

    std::vector< ActionStatePair > M_all_pass;
    std::vector< ActionStatePair > M_all_dribble;
    std::vector< ActionChainFirstStepCandidate > M_first_step_candidates;

    std::vector< ActionStatePair > M_raw_original_chain;
    std::vector< ActionStatePair > M_raw_best_chain;
    std::vector< ActionStatePair > M_best_chain;
    std::vector< ActionStatePair > M_best_chain_pass;
    std::vector< ActionStatePair > M_best_chain_danger;
    std::vector< ActionStatePair > M_result_one_kick;
    std::vector< ActionStatePair > M_result_one_kick_danger;

    bool M_danger_evaluation_enabled;
    bool M_central_raw_tiebreak_enabled;
    bool M_central_raw_tiebreak_applied;
    double M_central_raw_tiebreak_score_margin;
    double M_raw_original_evaluation;
    double M_raw_best_evaluation;
    GameAnalysisDecisionLog::LineBreakPassPreferenceRecord M_line_break_pass_preference;
    CenterInsideSelectionPreferenceState M_center_inside_selection_preference;
    double M_best_evaluation;
    double M_best_evaluation_pass;
    double M_best_evaluation_danger;
    double M_best_evaluation_one_kick;
    double M_best_evaluation_one_kick_danger;
    const char * M_final_choice_reason;

	void calculateResult( const rcsc::PlayerAgent * agent );
	void add_hold_to_result(const rcsc::WorldModel & wm);
	void add_nosafe_to_result();
    void add_onekick_to_result();
    void add_onekick_nosafe_to_result();
    bool choose_better_action(bool chose_onkick = false);
	void calculateResultChain( const rcsc::WorldModel & wm,
			unsigned long * n_evaluated );
	bool doSearch( const rcsc::WorldModel & wm,
			const PredictState & state,
			const std::vector< ActionStatePair > & path,
			std::vector< ActionStatePair > * result,
			double * result_evaluation,
			unsigned long * n_evaluated,
			unsigned long max_chain_length,
			long max_evaluate_limit );

	void calculateResultBestFirstSearch( const rcsc::WorldModel & wm,
			unsigned long * n_evaluated );

	void debugPrintCurrentState( const rcsc::WorldModel & wm );


public:
	/*!
      \brief constructor
      \param evaluator evaluator of each state
      \param generator action and state generator
      \param agent pointer to player agent
	 */
	bool is_anti_offense(const rcsc::WorldModel & wm);
	 ActionChainGraph( const FieldEvaluator::ConstPtr & evaluator,
             const ActionGenerator::ConstPtr & generator);

	 void calculate( const rcsc::PlayerAgent * agent )
	 {
		 calculateResult( agent );
	 }

	 const std::vector< ActionStatePair > & getAllChain() const
    		  {
         return M_best_chain;
    		  };

	 const CooperativeAction & getFirstAction() const
	 {
         return (*(M_best_chain.begin())).action();
	 };

	 const PredictState & getFirstState() const
	 {
         return (*(M_best_chain.begin())).state();
	 };

	 const PredictState & getFinalResult() const
	 {
         return (*(M_best_chain.rbegin())).state();
	 };

	 double bestEvaluation() const
	 {
		 return M_best_evaluation;
	 }

	 const std::vector< ActionStatePair > & rawBestChain() const
	 {
		 return M_raw_best_chain;
	 }

	 const std::vector< ActionStatePair > & rawOriginalChain() const
	 {
		 return M_raw_original_chain;
	 }

	 bool centralRawTieBreakEnabled() const
	 {
		 return M_central_raw_tiebreak_enabled;
	 }

	 bool dangerEvaluationEnabled() const
	 {
		 return M_danger_evaluation_enabled;
	 }

	 bool centralRawTieBreakApplied() const
	 {
		 return M_central_raw_tiebreak_applied;
	 }

	 double centralRawTieBreakScoreMargin() const
	 {
		 return M_central_raw_tiebreak_score_margin;
	 }

	 double rawOriginalEvaluation() const
	 {
		 return M_raw_original_evaluation;
	 }

	 double rawBestEvaluation() const
	 {
		 return M_raw_best_evaluation;
	 }

	 const char * finalChoiceReason() const
	 {
		 return M_final_choice_reason;
	 }

	 const GameAnalysisDecisionLog::LineBreakPassPreferenceRecord &
	 lineBreakPassPreference() const
	 {
		 return M_line_break_pass_preference;
	 }

	 const CenterInsideSelectionPreferenceState &
	 centerInsideSelectionPreference() const
	 {
		 return M_center_inside_selection_preference;
	 }

	 bool centerInsideSelectionPreferenceEvaluated() const
	 {
		 return M_center_inside_selection_preference.evaluated;
	 }

	 std::size_t bestChainLength() const
	 {
		 return M_best_chain.size();
	 }

	 bool bestChainContainsCategory( const CooperativeAction::ActionCategory category ) const;

	 const std::vector< ActionChainFirstStepCandidate > & firstStepCandidates() const
	 {
		 return M_first_step_candidates;
	 }

public:
	 static
	 void debug_send_chain( rcsc::PlayerAgent * agent,
			 const std::vector< ActionStatePair > & path );

	 static
	 void write_chain_log( const std::string & pre_log_message,
			 const rcsc::WorldModel & world,
			 const int count,
			 const std::vector< ActionStatePair > & path,
			 const double & eval );

	 static
	 void write_chain_log( const rcsc::WorldModel & world,
			 const int count,
			 const std::vector< ActionStatePair > & path,
			 const double & eval );
};

#endif
