#ifndef GAME_ANALYSIS_TRAINER_CONTEXT_H
#define GAME_ANALYSIS_TRAINER_CONTEXT_H

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

void
gameAnalysisWriteTrainerContext( rapidjson::Writer< rapidjson::StringBuffer > & writer );

#endif
