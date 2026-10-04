#include "p9_pass_vs_dribble_pareto_common.h"

#include <cmath>
#include <chrono>

namespace pv_pareto {

const char *
corridorFromAbsY( const double abs_y )
{
    if ( abs_y <= kCenterAbsYMax )
    {
        return "CENTER";
    }
    if ( abs_y <= kHalfSpaceAbsYMax )
    {
        return "HALF_SPACE";
    }
    return "WING";
}

bool
isForwardDx( const double dx )
{
    return dx >= kForwardDxMin;
}

bool
geEps( const double a, const double b )
{
    return a + kFloatEps >= b;
}

bool
gtEps( const double a, const double b )
{
    return a > b + kFloatEps;
}

bool
eqEps( const double a, const double b )
{
    return std::fabs( a - b ) <= kFloatEps;
}

namespace {

OpponentSample
predictOpp( const OpponentSample & o, const int cycles )
{
    OpponentSample out = o;
    if ( ! o.valid || o.ghost )
    {
        out.valid = false;
        return out;
    }
    const double t = static_cast< double >( cycles < 0 ? 0 : cycles );
    out.x = o.x + o.vx * t;
    out.y = o.y + o.vy * t;
    return out;
}

} // namespace

ActionMetrics
computeMetrics( const double ball_x,
                const double ball_y,
                const ActionEndpoint & endpoint,
                const OpponentSample * opps,
                const int n_opps )
{
    ActionMetrics m;
    if ( ! endpoint.observable || ! opps || n_opps < 0 )
    {
        m.observable = false;
        return m;
    }
    if ( endpoint.completion_cycles < 0 )
    {
        m.observable = false;
        return m;
    }

    m.completion_cycles = endpoint.completion_cycles;
    m.progress_x = endpoint.ball_x - ball_x;
    m.distance = std::hypot( endpoint.ball_x - ball_x, endpoint.ball_y - ball_y );

    double min_dist = 1.0e100;
    bool any_opp = false;
    int bypassed = 0;
    const bool forward_release = endpoint.ball_x > ball_x;

    for ( int i = 0; i < n_opps && i < kMaxOpponents; ++i )
    {
        const OpponentSample & o0 = opps[i];
        if ( ! o0.valid || o0.ghost )
        {
            continue;
        }
        const OpponentSample ot = predictOpp( o0, endpoint.completion_cycles );
        if ( ! ot.valid )
        {
            continue;
        }
        any_opp = true;
        const double d = std::hypot( ot.x - endpoint.ball_x, ot.y - endpoint.ball_y );
        if ( d < min_dist )
        {
            min_dist = d;
        }

        if ( forward_release )
        {
            // between: ball_x < opp_x0 AND opp_x0 <= end_x
            const bool between = ( ball_x < o0.x ) && ( o0.x <= endpoint.ball_x );
            // after: end_x > opp_x_T
            const bool ahead = endpoint.ball_x > ot.x;
            if ( between && ahead )
            {
                ++bypassed;
            }
        }
    }

    if ( ! any_opp )
    {
        // No valid opponents → pressure reserve not observable (cannot form min distance).
        m.observable = false;
        m.bypassed_opponents = 0;
        return m;
    }

    m.pressure_reserve = min_dist - kOpponentControlRadius;
    m.bypassed_opponents = bypassed;
    m.observable = true;
    return m;
}

ComparatorOutput
evaluateP0( const ComparatorInput & in )
{
    using clock = std::chrono::steady_clock;
    const auto t0 = clock::now();

    ComparatorOutput out;
    out.pareto_applied = 0;
    out.receiver = in.receiver_unum;
    out.pass_type = in.pass_type ? in.pass_type : "OTHER";
    out.shape = in.shape ? in.shape : "UNCLASSIFIED";
    out.decision = "DRIBBLE_RETAINED";

    if ( in.carrier_unum != 9 )
    {
        out.reason = "NOT_ELIGIBLE_CARRIER";
        out.compute_time_ns = std::chrono::duration_cast< std::chrono::nanoseconds >( clock::now() - t0 ).count();
        return out;
    }
    if ( ! in.selected_is_dribble )
    {
        out.reason = "NOT_ELIGIBLE_ACTION";
        out.compute_time_ns = std::chrono::duration_cast< std::chrono::nanoseconds >( clock::now() - t0 ).count();
        return out;
    }
    if ( ! in.has_central_pass )
    {
        out.reason = "NO_CENTRAL_PASS";
        out.compute_time_ns = std::chrono::duration_cast< std::chrono::nanoseconds >( clock::now() - t0 ).count();
        return out;
    }
    if ( ! in.pass_accepted || ! in.pass_valid_same_cycle )
    {
        out.reason = "PASS_INVALID";
        out.compute_time_ns = std::chrono::duration_cast< std::chrono::nanoseconds >( clock::now() - t0 ).count();
        return out;
    }
    if ( in.receiver_ghost || ! in.receiver_valid )
    {
        out.reason = "RECEIVER_GHOST";
        out.compute_time_ns = std::chrono::duration_cast< std::chrono::nanoseconds >( clock::now() - t0 ).count();
        return out;
    }
    if ( ! in.pass_forward )
    {
        out.reason = "PASS_NOT_FORWARD";
        out.compute_time_ns = std::chrono::duration_cast< std::chrono::nanoseconds >( clock::now() - t0 ).count();
        return out;
    }
    if ( ! in.pass_central_or_half )
    {
        out.reason = "PASS_NOT_CENTRAL_CORRIDOR";
        out.compute_time_ns = std::chrono::duration_cast< std::chrono::nanoseconds >( clock::now() - t0 ).count();
        return out;
    }

    out.dribble = computeMetrics( in.ball_x, in.ball_y, in.dribble, in.opponents, in.n_opponents );
    out.pass = computeMetrics( in.ball_x, in.ball_y, in.pass, in.opponents, in.n_opponents );

    if ( ! out.dribble.observable || ! out.pass.observable
         || ! in.dribble.observable || ! in.pass.observable )
    {
        out.reason = "METRIC_NOT_OBSERVABLE";
        out.compute_time_ns = std::chrono::duration_cast< std::chrono::nanoseconds >( clock::now() - t0 ).count();
        return out;
    }

    out.eligible = true;

    const bool prog_ge = geEps( out.pass.progress_x, out.dribble.progress_x );
    const bool pres_ge = geEps( out.pass.pressure_reserve, out.dribble.pressure_reserve );
    const bool byp_ge = out.pass.bypassed_opponents >= out.dribble.bypassed_opponents;

    out.strict_progress = gtEps( out.pass.progress_x, out.dribble.progress_x );
    out.strict_pressure = gtEps( out.pass.pressure_reserve, out.dribble.pressure_reserve );
    out.strict_bypass = out.pass.bypassed_opponents > out.dribble.bypassed_opponents;

    // Secondary descriptive
    out.p1_progress_only = out.strict_progress;
    out.p2_pressure_relief_only = geEps( out.pass.progress_x, 0.0 ) && out.strict_pressure;
    out.p3_line_break_only = out.strict_bypass && prog_ge;

    if ( prog_ge && pres_ge && byp_ge
         && ( out.strict_progress || out.strict_pressure || out.strict_bypass ) )
    {
        out.decision = "PASS_PREFERRED";
        out.reason = "PASS_PREFERRED";
    }
    else if ( prog_ge && pres_ge && byp_ge )
    {
        out.decision = "DRIBBLE_RETAINED";
        out.reason = "EXACT_TIE";
    }
    else if ( ! prog_ge )
    {
        out.decision = "DRIBBLE_RETAINED";
        out.reason = "PASS_LOWER_PROGRESS";
    }
    else if ( ! pres_ge )
    {
        out.decision = "DRIBBLE_RETAINED";
        out.reason = "PASS_LOWER_PRESSURE_RESERVE";
    }
    else
    {
        out.decision = "DRIBBLE_RETAINED";
        out.reason = "PASS_BYPASSES_FEWER";
    }

    out.compute_time_ns = std::chrono::duration_cast< std::chrono::nanoseconds >( clock::now() - t0 ).count();
    out.pareto_applied = 0;
    return out;
}

} // namespace pv_pareto
