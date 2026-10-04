// -*-c++-*-

/*!
  \file shoot_generator.h
  \brief shoot course generator class Header File
*/

/*
 *Copyright:

 Copyright (C) Hidehisa AKIYAMA

 This code is free software; you can redistribute it and/or
 modify it under the terms of the GNU Lesser General Public
 License as published by the Free Software Foundation; either
 version 3 of the License, or (at your option) any later version.

 This library is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY; without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 Lesser General Public License for more details.

 You should have received a copy of the GNU Lesser General Public
 License along with this library; if not, write to the Free Software
 Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  USA

 *EndCopyright:
 */

/////////////////////////////////////////////////////////////////////

#ifndef SHOOT_GENERATOR_H
#define SHOOT_GENERATOR_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/game_time.h>

#include <functional>
#include <vector>

namespace rcsc {
class AbstractPlayerObject;
class AngleDeg;
class PlayerAgent;
class PlayerObject;
class WorldModel;
}

/*!
  \class ShootGenerator
  \brief shoot course generator
 */
class ShootGenerator {
public:

    /*!
      \struct Course
      \brief shoot course
     */
    struct Course {
        int index_;
        rcsc::Vector2D target_point_; //!< target point on the goal line
        rcsc::Vector2D first_ball_vel_; //!< first ball velocity
        double first_ball_speed_; //!< first ball speed
        rcsc::AngleDeg ball_move_angle_; //!< shoot angle
        double ball_move_dist_; //!< ball move distance
        int ball_reach_step_; //!< ball reach step
        bool goalie_never_reach_; //!< true if goalie never reach the ball
        bool opponent_never_reach_; //!< true if goalie never reach the ball
        int kick_step_; //!< estimated kick step
        double score_; //!< evaluated value of this shoot
        double min_dif;
        /*!
          \brief constructor
          \param point shoot target point on the goal line
          \param speed first ball speed
          \param angle shoot angle
         */
        Course( const int index,
                const rcsc::Vector2D & target_point,
                const double & first_ball_speed,
                const rcsc::AngleDeg & ball_move_angle,
                const double & ball_move_dist,
                const int ball_reach_step )
            : index_( index ),
              target_point_( target_point ),
              first_ball_vel_( rcsc::Vector2D::polar2vector( first_ball_speed,
                                                             ball_move_angle ) ),
              first_ball_speed_( first_ball_speed ),
              ball_move_angle_( ball_move_angle ),
              ball_move_dist_( ball_move_dist ),
              ball_reach_step_( ball_reach_step ),
              goalie_never_reach_( true ),
              opponent_never_reach_( true ),
              kick_step_( 3 ),
              score_( 0 )
          { }
    };

    //! type of the Shot container
    typedef std::vector< Course > Container;

    /*!
      \struct ScoreCmp
      \brief function object to evaluate the shoot object
     */
    struct ScoreCmp
        : public std::binary_function< Course,
                                       Course,
                                       bool > {
        /*!
          \brief compare operator
          \param lhs left hand side argument
          \param rhs right hand side argument
         */
        result_type operator()( const first_argument_type & lhs,
                                const second_argument_type & rhs ) const
          {
              return lhs.score_ > rhs.score_;
          }
    };

private:

    //! search count
    int M_total_count;

    //! first ball position
    rcsc::Vector2D M_first_ball_pos;

    //! cached calculated shoot pathes
    Container M_courses;

    //! diagnostics for game analysis logging (observability only)
    double M_diag_opp_dist_thr;
    int M_diag_target_points_tested;
    int M_diag_courses_pushed;
    int M_diag_rejected_goalie_precheck;
    int M_diag_rejected_opponent_reach;
    int M_diag_rejected_inner_failed;
    int M_diag_rejected_other;
    const char * M_diag_early_exit;

    double M_diag_self_dist_to_goal;
    double M_diag_ball_dist_to_goal;
    bool M_diag_ball_in_final_third;

    int M_diag_targets_first_fail_goalie_precheck;
    int M_diag_targets_first_fail_opponent_reach;
    int M_diag_targets_first_fail_speed_search_failed;
    int M_diag_targets_first_fail_pushed;
    int M_diag_targets_first_fail_unknown;

    int M_diag_goalie_precheck_events;
    int M_diag_goalie_pos_count_min;
    int M_diag_goalie_pos_count_max;
    int M_diag_dir_count_min;
    int M_diag_dir_count_max;
    bool M_diag_goalie_precheck_diag_valid;
    int M_diag_goalie_out_of_goal_true_count;

    bool M_diag_goal_range_logged;
    double M_diag_goal_l_x;
    double M_diag_goal_l_y;
    double M_diag_goal_r_x;
    double M_diag_goal_r_y;
    double M_diag_goal_width_after_safe;

    bool M_diag_use_side_aware_shoot_goal;
    double M_diag_attack_goal_x;
    double M_diag_attack_goal_y;
    double M_diag_dist_to_left_goal;
    double M_diag_dist_to_right_goal;

    bool M_diag_opponent_reach_valid;
    int M_diag_opponent_reach_block_count;
    int M_diag_first_blocking_opponent_unum;
    int M_diag_most_frequent_blocking_opponent_unum;
    int M_diag_block_count_by_unum[12];
    double M_diag_nearest_blocking_opponent_dist_min;
    double M_diag_nearest_blocking_opponent_dist_sum;
    int M_diag_nearest_blocking_opponent_dist_samples;
    int M_diag_opponent_reach_cycle_diff_min;
    int M_diag_opponent_reach_cycle_diff_max;
    int M_diag_opponent_reach_cycle_diff_sum;
    int M_diag_opponent_reach_cycle_diff_samples;
    double M_diag_blocked_target_y_min;
    double M_diag_blocked_target_y_max;
    int M_diag_blocked_target_count;
    int M_diag_blocked_target_y_seen[64];
    int M_diag_current_target_index;
    rcsc::Vector2D M_diag_current_target_point;

    struct TargetBlockDiagEntry {
        int target_index = -1;
        rcsc::Vector2D target_point = rcsc::Vector2D::INVALIDATED;
        const char * target_lane = "";
        const char * first_fail_reason = "";
        int blocking_opponent_unum = 0;
        rcsc::Vector2D blocking_opponent_pos = rcsc::Vector2D::INVALIDATED;
        double blocking_opponent_dist_to_shot_path = -1.0;
        int opponent_reach_cycle = -1;
        int ball_travel_cycle = -1;
        int opponent_reach_margin = 0;
        bool blocker_is_goalie = false;
        int nearest_opponent_to_ball_unum = 0;
        double nearest_opponent_to_ball_dist = -1.0;
        int nearest_opponent_to_self_unum = 0;
        double nearest_opponent_to_self_dist = -1.0;
        rcsc::Vector2D goalie_pos = rcsc::Vector2D::INVALIDATED;
        double goalie_dist_to_target_line = -1.0;
    };
    std::vector< TargetBlockDiagEntry > M_diag_target_block_details;

    void resetDiagnostics();
    void setCurrentTargetContext( const int target_index,
                                  const rcsc::Vector2D & target_point );
    void recordTargetBlockDetail( const rcsc::WorldModel & wm,
                                  const char * first_fail_reason,
                                  const rcsc::AbstractPlayerObject * blocker,
                                  const rcsc::Vector2D & blocker_pos,
                                  const bool blocker_pos_valid,
                                  const double blocker_dist_to_shot_path,
                                  const int opponent_reach_cycle,
                                  const int ball_travel_cycle,
                                  const int opponent_reach_margin );
    void recordOpponentReachBlock( const int opponent_unum,
                                   const double opponent_to_ball_dist,
                                   const double target_y,
                                   const int ball_cycle,
                                   const int opp_reach_cycle_adj );
    void finalizeOpponentReachDiagnostics();
    void recordGoaliePrecheckDiag( const rcsc::WorldModel & wm,
                                   const rcsc::AbstractPlayerObject * goalie,
                                   const rcsc::AngleDeg & ball_move_angle );
    void recordTargetFirstFail( int first_fail_kind );
    void maybeLogDiagnostics( const rcsc::WorldModel & wm );

    // private for singleton
    ShootGenerator();

    // not used
    ShootGenerator( const ShootGenerator & );
    const ShootGenerator & operator=( const ShootGenerator & );
public:

    static
    ShootGenerator & instance();

    void generate( const rcsc::WorldModel & wm ,double opp_dist_thr);

    /*!
      \brief calculate the shoot and return the container
      \param agent const pointer to the agent
      \return const reference to the shoot container
     */
    const Container & courses( const rcsc::WorldModel & wm, double thr = 0 )
      {
          generate( wm , thr);
          return M_courses;
      }

    int diagCoursesPushed() const
      {
          return M_diag_courses_pushed;
      }

    int diagTargetPointsTested() const
      {
          return M_diag_target_points_tested;
      }

private:

    void clear();

    void createShoot( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & target_point ,
                      const double & opp_dist_thr);

    bool createShoot( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & target_point,
                      const double & first_ball_speed,
                      const rcsc::AngleDeg & ball_move_angle,
                      const double & ball_move_dist,
                      const double & opp_dist_thr);

    bool maybeGoalieCatch( const rcsc::PlayerObject * goalie,
                           Course & course );

    bool opponentCanReach( const rcsc::PlayerObject * opponent,
                           Course & course,
                           const rcsc::WorldModel & wm ,
                           const double & opp_dist_thr,
                           int & nearest_step_diff);

    void evaluateCourses( const rcsc::WorldModel & wm );

    static bool shouldShootSafe( const rcsc::WorldModel & wm);
};

#endif
