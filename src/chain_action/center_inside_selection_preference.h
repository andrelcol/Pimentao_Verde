#ifndef CENTER_INSIDE_SELECTION_PREFERENCE_H
#define CENTER_INSIDE_SELECTION_PREFERENCE_H

#include "action_state_pair.h"

#include <rcsc/geom/vector_2d.h>

class ChainActionSetting;
struct GameAnalysisCandidateScoreBreakdown;
struct ActionChainFirstStepCandidate;

namespace rcsc {
class WorldModel;
}

struct CenterInsideSelectionPreferenceState {
    bool evaluated = false;
    bool behavior_enabled = false;
    bool would_override = false;
    bool override_applied = false;
    bool center_circulation = false;
    const char * reject_reason = "";
    const char * override_reason = "";
    const char * quality_class = "";

    char selected_original_type[24];
    double selected_original_score = -1.0e10;
    char selected_original_lane[16];
    rcsc::Vector2D selected_original_target;
    int selected_original_receiver = 0;

    char override_candidate_type[24];
    double override_candidate_score = -1.0e10;
    int override_candidate_rank = -1;
    int override_candidate_receiver = 0;
    char override_candidate_lane[16];
    rcsc::Vector2D override_candidate_target;

    double score_gap = 0.0;
    double receiver_mark_dist = -1.0;
    bool safe_candidate = false;
    bool safe_with_noise = false;

    double inside_progress_x = -1.0e10;
    double inside_goal_distance_delta = -1.0e10;
    double selected_progress_x = -1.0e10;
};

void
applyCenterInsideSelectionPreference(
    const rcsc::WorldModel & wm,
    std::vector< ActionStatePair > & chain,
    const std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
    const ChainActionSetting * setting,
    bool danger_evaluation_enabled,
    double * selected_score,
    const char ** final_choice_reason,
    CenterInsideSelectionPreferenceState * state );

#endif
