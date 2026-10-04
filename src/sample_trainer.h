// -*-c++-*-

/*
 *Copyright:

 Copyright (C) Hidehisa AKIYAMA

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

#ifndef SAMPLE_TRAINER_H
#define SAMPLE_TRAINER_H

#include <rcsc/trainer/trainer_agent.h>
#include <rcsc/geom/vector_2d.h>

class SampleTrainer
    : public rcsc::TrainerAgent {
private:

public:

    SampleTrainer();

    virtual
    ~SampleTrainer();

protected:

    virtual
    bool initImpl( rcsc::CmdLineParser & cmd_parser );

    virtual
    void actionImpl();


private:

    void applyPenaltyQuickWinLayout();
    void applySideAwareShootRightLayout();
    void applyControlledShootLayout( const char * scenario_name,
                                     const double dist_to_goal );
    void writeTrainerScenarioMeta( const char * scenario_name,
                                   int scenario_start_cycle,
                                   int cycle_since_start,
                                   const rcsc::Vector2D & carrier_pos,
                                   const rcsc::Vector2D & ball_pos,
                                   const char * opponent_layout ) const;
    void runControlledShootScenarioLoop( const char * scenario_log_tag,
                                         const double default_dist_to_goal );
    void sampleAction();
    void recoverForever();
    void doSubstitute();
    void doKeepaway();
    bool exist_opp_kickable();

};

#endif
