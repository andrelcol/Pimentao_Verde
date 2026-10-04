# player
add_executable(sample_player
basic_actions/basic_actions.cpp
basic_actions/bhv_before_kick_off.cpp
basic_actions/bhv_emergency.cpp
basic_actions/bhv_go_to_point_look_ball.cpp
basic_actions/bhv_scan_field.cpp
basic_actions/body_advance_ball2009.cpp
basic_actions/body_clear_ball2009.cpp
basic_actions/body_intercept2009.cpp
basic_actions/body_intercept2018.cpp
basic_actions/body_dribble2008.cpp
basic_actions/body_go_to_point.cpp
basic_actions/body_go_to_point_dodge.cpp
basic_actions/body_hold_ball2008.cpp
basic_actions/body_turn_to_tackle.cpp
basic_actions/body_kick_one_step.cpp
basic_actions/body_kick_to_relative.cpp
basic_actions/body_pass.cpp
basic_actions/body_smart_kick.cpp
basic_actions/body_stop_ball.cpp
basic_actions/body_stop_dash.cpp
basic_actions/focus_move_to_point.cpp
basic_actions/focus_reset.cpp
basic_actions/intention_dribble2008.cpp
basic_actions/intention_time_limit_action.cpp
basic_actions/intercept_evaluator.cpp
basic_actions/kick_table.cpp
basic_actions/neck_scan_field.cpp
basic_actions/neck_scan_players.cpp
basic_actions/neck_turn_to_ball_and_player.cpp
basic_actions/neck_turn_to_ball_or_scan.cpp
basic_actions/neck_turn_to_goalie_or_scan.cpp
basic_actions/neck_turn_to_player_or_scan.cpp
basic_actions/neck_turn_to_low_conf_teammate.cpp
basic_actions/view_synch.cpp
basic_actions/body_intercept_plan.cpp
lib/pimentao_verde_say_message_builder.cpp
lib/pimentao_verde_say_message_parser.cpp
  strategy.cpp
setplay/bhv_set_play_goal_kick.cpp
setplay/bhv_set_play.cpp
setplay/bhv_go_to_static_ball.cpp
setplay/bhv_penalty_kick.cpp
setplay/bhv_set_play_indirect_free_kick.cpp
setplay/bhv_set_play_free_kick.cpp
setplay/bhv_set_play_kick_off.cpp
setplay/bhv_their_goal_kick_move.cpp
setplay/bhv_custom_before_kick_off.cpp
setplay/bhv_set_play_kick_in.cpp
setplay/bhv_prepare_set_play_kick.cpp
setplay/intention_wait_after_set_play_kick.cpp
intention_receive.cpp
roles/soccer_role.cpp
roles/role_goalie.cpp
roles/role_player.cpp
roles/role_sample.cpp
sample_field_evaluator.cpp
sample_field_evaluator_diagnostic.cpp
sample_freeform_message_parser.cpp
sample_freeform_message.cpp
move_off/bhv_scape.cpp
move_off/bhv_unmark2019.cpp
move_off/bhv_offensive_move.cpp
move_off/p9_half_space_support.cpp
move_off/p9_half_space_receive_pocket.cpp
move_off/p9_u10_macro_half_space_support.cpp
move_off/bhv_scape_voronoi.cpp
move_off/bhv_unmark.cpp
main_player.cpp
data_extractor/DEState.cpp
data_extractor/offensive_data_extractor_v1.cpp
data_extractor/offensive_data_extractor.cpp
sample_communication.cpp
calculate_offensive_opponents.cpp
neck/view_tactical.cpp
neck/neck_offensive_intercept_neck.cpp
neck/neck_decision.cpp
neck/neck_default_intercept_neck.cpp
neck/next_pass_predictor.cpp
neck/next_pass_dnn_shadow.cpp
neck/next_pass_dnn_neck_mechanism_probe.cpp
neck/next_pass_dnn_neck_actuation.cpp
neck/next_pass_dnn_neck_randomized_pilot.cpp
goalie/neck_goalie_turn_neck.cpp
goalie/bhv_goalie_basic_move.cpp
goalie/bhv_goalie_free_kick.cpp
goalie/bhv_goalie_chase_ball.cpp
bhv_basic_offensive_kick.cpp
sample_player.cpp
debug/game_analysis_logger.cpp
debug/v222_possession_trial.cpp
debug/k0_v212_randomized_pilot.cpp
debug/c3_hybrid_shadow.cpp
debug/p9_pressure_relief_touch_k0.cpp
debug/game_analysis_context.cpp
debug/game_analysis_shoot_log.cpp
debug/game_analysis_trainer_context.cpp
debug/game_analysis_chain_shoot_trace.cpp
debug/game_analysis_chain_shoot_plan_followup.cpp
debug/game_analysis_wing_progression_pass_support.cpp
debug/game_analysis_chain_candidate_breakdown.cpp
debug/game_analysis_wing_progression_choice_score.cpp
debug/game_analysis_wing_support_pass_rescore_dryrun.cpp
debug/game_analysis_p9_to_u10_escape_chain_score_audit.cpp
debug/game_analysis_p9_u10_wing_escape_preference_audit.cpp
debug/game_analysis_p9_u10_pass_execution_audit.cpp
debug/game_analysis_wing_dribble_vs_support_pass_score.cpp
debug/game_analysis_wing_support_pass_target_audit.cpp
debug/game_analysis_wing_support_pass_target_reject_audit.cpp
debug/game_analysis_wing_support_pass_lane_blocker_audit.cpp
debug/game_analysis_wing_blocked_corridor_exit_audit.cpp
debug/game_analysis_wing_blocked_corridor_exit_choice_score.cpp
debug/game_analysis_pre_trap_pass_to_9_decision_audit.cpp
debug/game_analysis_pass_to_9_trap_risk_penalty_log.cpp
debug/game_analysis_p9_wing_trap_dribble_penalty_log.cpp
debug/game_analysis_p9_explicit_wing_cut_in_log.cpp
debug/game_analysis_blocked_wing_inside_dribble_selection_trace.cpp
debug/game_analysis_blocked_wing_inside_preference_log.cpp
debug/game_analysis_blocked_wing_progressive_open_audit.cpp
debug/game_analysis_blocked_wing_inside_dribble_safety_audit.cpp
debug/game_analysis_center_inside_selection_preference_probe.cpp
debug/game_analysis_u10_second_line_runner_probe.cpp
debug/game_analysis_finalists_attack_inspired_probe.cpp
debug/p9_pass_vs_dribble_pareto_common.cpp
debug/game_analysis_p9_pass_vs_dribble_pareto_shadow.cpp
debug/game_analysis_chain_planned_second_step_shoot_log.cpp
debug/game_analysis_goal_terminal_rescore.cpp
debug/game_analysis_decision_log.cpp
debug/game_analysis_p9_presupport_u10_log.cpp
debug/game_analysis_p9_u10_macro_half_space_support_log.cpp
debug/game_analysis_p9_half_space_receive_pocket_log.cpp
debug/game_analysis_p9_u11_short_escape_log.cpp
debug/game_analysis_progression_log.cpp
bhv_basic_move.cpp
sample_coach.cpp
setting.cpp
move_def/bhv_defensive_move.cpp
move_def/mark_position_finder.cpp
move_def/bhv_basic_tackle.cpp
move_def/bhv_mark_decision_greedy.cpp
move_def/bhv_block.cpp
move_def/bhv_mark_decisions.cpp
move_def/best_match_finder.cpp
move_def/bhv_mark_execute.cpp
move_def/pimentao_verde_interceptable.cpp
sample_trainer.cpp
chain_action/self_pass_generator.cpp
chain_action/simple_pass_checker.cpp
chain_action/simple_pass_checker_diagnostic.cpp
chain_action/bhv_chain_action.cpp
chain_action/blocked_wing_inside_dribble_preference.cpp
chain_action/center_inside_selection_preference.cpp
chain_action/pass_to_9_trap_risk_penalty.cpp
chain_action/p9_wing_trap_dribble_penalty.cpp
chain_action/p9_explicit_wing_cut_in_candidates.cpp
chain_action/p9_u10_wing_escape_preference.cpp
chain_action/chain_planned_second_step_shoot.cpp
chain_action/actgen_short_dribble.cpp
chain_action/actgen_improved_dribble.cpp
chain_action/bhv_improved_dribble.cpp
chain_action/bhv_one_vs_one_feint.cpp
chain_action/DataExtractor.cpp
chain_action/strict_check_pass_generator.cpp
chain_action/actgen_shoot.cpp
chain_action/action_chain_graph.cpp
chain_action/cross_generator.cpp
chain_action/shoot_generator.cpp
chain_action/pass.cpp
chain_action/clear_ball.cpp
chain_action/field_analyzer.cpp
chain_action/short_dribble_generator.cpp
chain_action/actgen_direct_pass.cpp
chain_action/bhv_pass_kick_find_receiver.cpp
chain_action/clear_generator.cpp
chain_action/cooperative_action.cpp
chain_action/action_chain_holder.cpp
chain_action/predict_state.cpp
chain_action/body_force_shoot.cpp
chain_action/actgen_simple_dribble.cpp
chain_action/bhv_strict_check_shoot.cpp
chain_action/smart_shoot_evaluator.cpp
chain_action/bhv_smart_shoot.cpp
chain_action/bhv_open_goal_shoot.cpp
chain_action/hold_ball.cpp
chain_action/actgen_cross.cpp
chain_action/dribble.cpp
chain_action/shoot.cpp
chain_action/bhv_normal_dribble.cpp
chain_action/neck_turn_to_receiver.cpp
chain_action/tackle_generator.cpp
chain_action/actgen_self_pass.cpp
chain_action/actgen_strict_check_pass.cpp
dkm/dkm.hpp
denoising/localization_denoiser.cpp
denoising/localization_denoiser_by_action.cpp
denoising/localization_denoiser_by_area.cpp)

target_include_directories(sample_player
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src/
  ${PROJECT_SOURCE_DIR}/src/chain_action
  ${PROJECT_SOURCE_DIR}/src/move_def
  ${PROJECT_SOURCE_DIR}/src/goalie
  ${PROJECT_SOURCE_DIR}/src/neck
  ${PROJECT_SOURCE_DIR}/src/data_extractor
  ${PROJECT_SOURCE_DIR}/src/move_off
  ${PROJECT_SOURCE_DIR}/src/roles
  ${PROJECT_SOURCE_DIR}/src/setplay
  ${PROJECT_SOURCE_DIR}/src/denoising
  ${PROJECT_BINARY_DIR}
  ${RAPIDJSON_INCLUDE_DIR}
  PUBLIC
  ${Boost_INCLUDE_DIRS}
  ${LIBRCSC_INCLUDE_DIR}
  )
add_dependencies(sample_player rapidjson)

target_link_libraries(sample_player
  PUBLIC
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )

set_target_properties(sample_player
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

# Shared pure C3 evaluator (one object file → identical FP results in player + replay).
add_library(c3_hybrid_shadow_eval_lib STATIC
  debug/c3_hybrid_shadow_eval.cpp
  )
target_include_directories(c3_hybrid_shadow_eval_lib
  PUBLIC
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${RAPIDJSON_INCLUDE_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
add_dependencies(c3_hybrid_shadow_eval_lib rapidjson)
target_compile_options(c3_hybrid_shadow_eval_lib PRIVATE -O3 -ffp-contract=off)
target_link_libraries(sample_player PUBLIC c3_hybrid_shadow_eval_lib)

# Pure K0 touch evaluator (shared by player + offline replay).
add_library(p9_pressure_relief_touch_k0_eval_lib STATIC
  debug/p9_pressure_relief_touch_k0_eval.cpp
  )
target_include_directories(p9_pressure_relief_touch_k0_eval_lib
  PUBLIC
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${RAPIDJSON_INCLUDE_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
add_dependencies(p9_pressure_relief_touch_k0_eval_lib rapidjson)
target_compile_options(p9_pressure_relief_touch_k0_eval_lib PRIVATE -O3 -ffp-contract=off)
target_link_libraries(sample_player PUBLIC p9_pressure_relief_touch_k0_eval_lib)

# K0 V2.1 certified same-cycle tackle gate (pure; shared by player/fixtures/replay/bench).
add_library(p9_pressure_relief_touch_k0_v21_gate_lib STATIC
  debug/p9_pressure_relief_touch_k0_v21_gate.cpp
  )
target_include_directories(p9_pressure_relief_touch_k0_v21_gate_lib
  PUBLIC
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
target_compile_options(p9_pressure_relief_touch_k0_v21_gate_lib PRIVATE -O3 -ffp-contract=off)
target_link_libraries(sample_player PUBLIC p9_pressure_relief_touch_k0_v21_gate_lib)

# Offline C3 parity replay (reuses pure evaluator; no agent behavior).
add_executable(c3_parity_replay
  debug/c3_parity_replay_main.cpp
  )
target_include_directories(c3_parity_replay
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${RAPIDJSON_INCLUDE_DIR}
  PUBLIC
  ${Boost_INCLUDE_DIRS}
  ${LIBRCSC_INCLUDE_DIR}
  )
add_dependencies(c3_parity_replay rapidjson)
target_link_libraries(c3_parity_replay
  PUBLIC
  c3_hybrid_shadow_eval_lib
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )
set_target_properties(c3_parity_replay
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

# Offline K0 parity replay.
add_executable(k0_parity_replay
  debug/k0_parity_replay_main.cpp
  )
target_include_directories(k0_parity_replay
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${RAPIDJSON_INCLUDE_DIR}
  PUBLIC
  ${Boost_INCLUDE_DIRS}
  ${LIBRCSC_INCLUDE_DIR}
  )
add_dependencies(k0_parity_replay rapidjson)
target_link_libraries(k0_parity_replay
  PUBLIC
  p9_pressure_relief_touch_k0_eval_lib
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )
set_target_properties(k0_parity_replay
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

# K0 V2.1 fixtures executable (shared gate lib).
add_executable(k0_v21_fixtures
  debug/k0_v21_fixtures_main.cpp
  )
target_include_directories(k0_v21_fixtures
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
target_link_libraries(k0_v21_fixtures
  PUBLIC
  p9_pressure_relief_touch_k0_v21_gate_lib
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )
set_target_properties(k0_v21_fixtures
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

# K0 V2.1 Release microbenchmark.
add_executable(k0_v21_benchmark
  debug/k0_v21_benchmark_main.cpp
  )
target_include_directories(k0_v21_benchmark
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
target_compile_options(k0_v21_benchmark PRIVATE -O3 -ffp-contract=off)
target_link_libraries(k0_v21_benchmark
  PUBLIC
  p9_pressure_relief_touch_k0_v21_gate_lib
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )
set_target_properties(k0_v21_benchmark
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

# K0 V2.1 historical/prospective parity replay (shared gate lib).
add_executable(k0_v21_parity_replay
  debug/k0_v21_parity_replay_main.cpp
  )
target_include_directories(k0_v21_parity_replay
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${RAPIDJSON_INCLUDE_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
add_dependencies(k0_v21_parity_replay rapidjson)
target_link_libraries(k0_v21_parity_replay
  PUBLIC
  p9_pressure_relief_touch_k0_v21_gate_lib
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )
set_target_properties(k0_v21_parity_replay
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

# K0 V2.1.2 conservative gate + NO_VALID_OPPONENT (pure; shared).
add_library(p9_pressure_relief_touch_k0_v212_gate_lib STATIC
  debug/p9_pressure_relief_touch_k0_v212_gate.cpp
  )
target_include_directories(p9_pressure_relief_touch_k0_v212_gate_lib
  PUBLIC
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
target_compile_options(p9_pressure_relief_touch_k0_v212_gate_lib PRIVATE -O3 -ffp-contract=off)
target_link_libraries(sample_player PUBLIC p9_pressure_relief_touch_k0_v212_gate_lib)

add_executable(next_pass_dnn_fixtures
  debug/next_pass_dnn_fixtures_main.cpp
)
add_executable(next_pass_dnn_neck_probe_fixtures
  debug/next_pass_dnn_neck_probe_fixtures_main.cpp
)
target_compile_options(next_pass_dnn_neck_probe_fixtures PRIVATE -O2)
set_target_properties(next_pass_dnn_neck_probe_fixtures
  PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}"
)
target_include_directories(next_pass_dnn_fixtures
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_BINARY_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
target_compile_options(next_pass_dnn_fixtures PRIVATE -O3 -ffp-contract=off)
target_link_libraries(next_pass_dnn_fixtures
  PUBLIC
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )
set_target_properties(next_pass_dnn_fixtures
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

add_executable(k0_v212_fixtures
  debug/k0_v212_fixtures_main.cpp
  )
target_include_directories(k0_v212_fixtures
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
target_link_libraries(k0_v212_fixtures
  PUBLIC
  p9_pressure_relief_touch_k0_v212_gate_lib
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )
set_target_properties(k0_v212_fixtures
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

add_executable(k0_v212_benchmark
  debug/k0_v212_benchmark_main.cpp
  )
target_include_directories(k0_v212_benchmark
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
target_compile_options(k0_v212_benchmark PRIVATE -O3 -ffp-contract=off)
target_link_libraries(k0_v212_benchmark
  PUBLIC
  p9_pressure_relief_touch_k0_v212_gate_lib
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )
set_target_properties(k0_v212_benchmark
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

add_executable(k0_v212_parity_replay
  debug/k0_v212_parity_replay_main.cpp
  )
target_include_directories(k0_v212_parity_replay
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src
  ${PROJECT_SOURCE_DIR}/src/debug
  ${PROJECT_BINARY_DIR}
  ${RAPIDJSON_INCLUDE_DIR}
  ${LIBRCSC_INCLUDE_DIR}
  )
add_dependencies(k0_v212_parity_replay rapidjson)
target_link_libraries(k0_v212_parity_replay
  PUBLIC
  p9_pressure_relief_touch_k0_v212_gate_lib
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )
set_target_properties(k0_v212_parity_replay
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

# coach
add_executable(sample_coach
	  sample_freeform_message.cpp
	  sample_coach.cpp
	  main_coach.cpp
	  )

	target_include_directories(sample_coach
	  PRIVATE
	  ${PROJECT_SOURCE_DIR}/src/
	  ${PROJECT_BINARY_DIR}
	  PUBLIC
	  ${Boost_INCLUDE_DIRS}
	  ${LIBRCSC_INCLUDE_DIR}
	  )

	target_link_libraries(sample_coach
	  PUBLIC
	  ${LIBRCSC_LIB}
	  Boost::system
	  ZLIB::ZLIB
	  )

	set_target_properties(sample_coach
	  PROPERTIES
	  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
	  )

# trainer (optional; use PV_TRAINER_SCENARIO=side_aware_shoot_right)
add_executable(sample_trainer
  sample_trainer.cpp
  main_trainer.cpp
  )

target_include_directories(sample_trainer
  PRIVATE
  ${PROJECT_SOURCE_DIR}/src/
  ${PROJECT_BINARY_DIR}
  PUBLIC
  ${Boost_INCLUDE_DIRS}
  ${LIBRCSC_INCLUDE_DIR}
  )

target_link_libraries(sample_trainer
  PUBLIC
  ${LIBRCSC_LIB}
  Boost::system
  ZLIB::ZLIB
  )

set_target_properties(sample_trainer
  PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${PROJECT_BINARY_DIR}/src
  )

# generate shell scripts and copy them to the binary direcotry as an executable script
configure_file(
  ${PROJECT_SOURCE_DIR}/src/start.sh.in
  ${PROJECT_BINARY_DIR}${CMAKE_FILES_DIRECTORY}/start.sh
  @ONLY
  )
file(
  COPY ${PROJECT_BINARY_DIR}${CMAKE_FILES_DIRECTORY}/start.sh
  DESTINATION ${PROJECT_BINARY_DIR}/src
  FILE_PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ GROUP_EXECUTE WORLD_READ WORLD_EXECUTE
  )

configure_file(
  ${PROJECT_SOURCE_DIR}/src/keepaway.sh.in
  ${PROJECT_BINARY_DIR}${CMAKE_FILES_DIRECTORY}/keepaway.sh
  @ONLY
  )
file(
  COPY ${PROJECT_BINARY_DIR}${CMAKE_FILES_DIRECTORY}/keepaway.sh
  DESTINATION ${PROJECT_BINARY_DIR}/src
  FILE_PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ GROUP_EXECUTE WORLD_READ WORLD_EXECUTE
  )

configure_file(
  ${PROJECT_SOURCE_DIR}/src/train.sh.in
  ${PROJECT_BINARY_DIR}${CMAKE_FILES_DIRECTORY}/train.sh
  @ONLY
  )
file(
  COPY ${PROJECT_BINARY_DIR}${CMAKE_FILES_DIRECTORY}/train.sh
  DESTINATION ${PROJECT_BINARY_DIR}/src
  FILE_PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ GROUP_EXECUTE WORLD_READ WORLD_EXECUTE
  )

# copy other files to the binary direcotry
file(COPY
  formations-dt player.conf coach.conf start-debug.sh start-offline.sh auto.sh github.sh
  DESTINATION ${PROJECT_BINARY_DIR}/src/
  )
# logo da equipa (team graphic no monitor) - como itandroids: team_logo.xpm
# Copiado na configuração e em cada build
if(EXISTS ${PROJECT_SOURCE_DIR}/team_logo.xpm)
  file(COPY ${PROJECT_SOURCE_DIR}/team_logo.xpm DESTINATION ${PROJECT_BINARY_DIR}/src)
  add_custom_target(copy_team_logo ALL
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${PROJECT_SOURCE_DIR}/team_logo.xpm" "${PROJECT_BINARY_DIR}/src/team_logo.xpm"
    COMMENT "Atualizar team_logo.xpm em build/src"
    VERBATIM
  )
  add_dependencies(sample_coach copy_team_logo)
  add_dependencies(sample_player copy_team_logo)
endif()
if(EXISTS ${PROJECT_SOURCE_DIR}/logo.xpm)
  file(COPY ${PROJECT_SOURCE_DIR}/logo.xpm DESTINATION ${PROJECT_BINARY_DIR}/src)
  add_custom_target(copy_logo ALL
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${PROJECT_SOURCE_DIR}/logo.xpm" "${PROJECT_BINARY_DIR}/src/logo.xpm"
    COMMENT "Atualizar logo.xpm em build/src"
    VERBATIM
  )
  add_dependencies(sample_coach copy_logo)
  add_dependencies(sample_player copy_logo)
endif()

file(
  COPY data
  DESTINATION ${PROJECT_BINARY_DIR}/src
  )

# Runtime loads ./data/settings/ relative to build/src (see start.sh).
# Configure-time COPY data/ above can leave JSON stale; re-sync settings on every build.
set( TEAM_SETTINGS_SRC "${PROJECT_SOURCE_DIR}/src/data/settings" )
set( TEAM_SETTINGS_DST "${PROJECT_BINARY_DIR}/src/data/settings" )
add_custom_target( copy_team_settings ALL
  COMMAND ${CMAKE_COMMAND} -E make_directory "${TEAM_SETTINGS_DST}"
  COMMAND ${CMAKE_COMMAND} -E copy_directory "${TEAM_SETTINGS_SRC}" "${TEAM_SETTINGS_DST}"
  COMMENT "Sync src/data/settings -> build/src/data/settings (runtime JSON)"
  VERBATIM
  )
add_dependencies( sample_player copy_team_settings )
add_dependencies( sample_coach copy_team_settings )