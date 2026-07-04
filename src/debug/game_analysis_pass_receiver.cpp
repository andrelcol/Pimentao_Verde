#include "game_analysis_pass_receiver.h"

#include "game_analysis_context.h"

#include <rcsc/player/world_model.h>
#include <rcsc/player/player_object.h>

namespace {

double
nearestOpponentToPoint( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & point )
{
    double best = -1.0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 )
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

} // namespace

void
gameAnalysisFillPassReceiver( const rcsc::WorldModel & wm,
                              const int receiver_unum,
                              const rcsc::Vector2D & receive_point,
                              GameAnalysisPassReceiverInfo & rec )
{
    const rcsc::AbstractPlayerObject * receiver = wm.ourPlayer( receiver_unum );
    if ( receiver && receiver->unum() > 0 )
    {
        rec.receiver_dist_to_goal = gameAnalysisDistToGoal( wm, receiver->pos() );
    }
    else if ( receive_point.isValid() )
    {
        rec.receiver_dist_to_goal = gameAnalysisDistToGoal( wm, receive_point );
    }

    const rcsc::Vector2D check_pos
        = ( receive_point.isValid()
            ? receive_point
            : ( receiver ? receiver->pos() : rcsc::Vector2D::INVALIDATED ) );
    if ( check_pos.isValid() )
    {
        rec.receiver_nearest_opp_dist = nearestOpponentToPoint( wm, check_pos );
    }
}
