// Pure shared evaluator for P9_PASS_VS_DRIBBLE_PARETO_SHADOW_V1.
// No WorldModel, no globals, no action mutation. C++ source of truth.
#ifndef P9_PASS_VS_DRIBBLE_PARETO_COMMON_H
#define P9_PASS_VS_DRIBBLE_PARETO_COMMON_H

#include <cstddef>

namespace pv_pareto {

static constexpr double kOpponentControlRadius = 1.085;
static constexpr double kFloatEps = 1.0e-9;
static constexpr double kForwardDxMin = 0.5;
static constexpr double kCenterAbsYMax = 8.5;
static constexpr double kHalfSpaceAbsYMax = 20.0;
static constexpr int kMaxOpponents = 11;

struct OpponentSample
{
    double x = 0.0; // attack frame
    double y = 0.0;
    double vx = 0.0;
    double vy = 0.0;
    bool valid = false;
    bool ghost = false;
};

struct ActionEndpoint
{
    double ball_x = 0.0; // attack-frame predicted ball at completion
    double ball_y = 0.0;
    int completion_cycles = 0;
    bool observable = false;
};

struct ActionMetrics
{
    double progress_x = 0.0;
    double pressure_reserve = 0.0;
    int bypassed_opponents = 0;
    int completion_cycles = 0;
    double distance = 0.0;
    bool observable = false;
};

struct ComparatorInput
{
    int carrier_unum = 0;
    bool selected_is_dribble = false;
    double ball_x = 0.0; // attack frame
    double ball_y = 0.0;

    ActionEndpoint dribble;
    ActionEndpoint pass;

    bool has_central_pass = false;
    bool pass_accepted = false;
    bool pass_valid_same_cycle = false;
    bool pass_forward = false;
    bool pass_central_or_half = false;
    bool receiver_valid = false;
    bool receiver_ghost = false;
    int receiver_unum = -1;
    const char * pass_type = "OTHER"; // DIRECT_PASS / LEAD_PASS / THROUGH_PASS
    const char * corridor = "NOT_OBSERVABLE";
    const char * shape = "UNCLASSIFIED";

    OpponentSample opponents[kMaxOpponents];
    int n_opponents = 0;

    // Descriptive only (not used by P0)
    double dribble_eval = 0.0;
    double pass_eval = 0.0;
    int dribble_rank = -1;
    int pass_rank = -1;
};

struct ComparatorOutput
{
    bool eligible = false;
    const char * decision = "DRIBBLE_RETAINED"; // PASS_PREFERRED | DRIBBLE_RETAINED
    const char * reason = "NOT_ELIGIBLE_ACTION";
    ActionMetrics dribble;
    ActionMetrics pass;
    bool strict_progress = false;
    bool strict_pressure = false;
    bool strict_bypass = false;
    int receiver = -1;
    const char * pass_type = "OTHER";
    const char * shape = "UNCLASSIFIED";
    bool p1_progress_only = false;
    bool p2_pressure_relief_only = false;
    bool p3_line_break_only = false;
    long long compute_time_ns = 0;
    int pareto_applied = 0; // always 0
};

const char * corridorFromAbsY( double abs_y );
bool isForwardDx( double dx );
bool geEps( double a, double b );
bool gtEps( double a, double b );
bool eqEps( double a, double b );

ActionMetrics computeMetrics( double ball_x,
                              double ball_y,
                              const ActionEndpoint & endpoint,
                              const OpponentSample * opps,
                              int n_opps );

ComparatorOutput evaluateP0( const ComparatorInput & in );

} // namespace pv_pareto

#endif
