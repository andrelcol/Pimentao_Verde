# BUILD_REPORT_A — MAY20_CANDIDATE

- Worktree: `/tmp/pv_may20_candidate_20261004_102943` (detached `2a7d845`, no branch)
- Overlay: Cursor `StC7.json` → `src/data/settings/pimentao_verde.json` only
- Source repair: none (`MAY20_CANDIDATE_REQUIRES_SOURCE_REPAIR` not raised)
- Compiler: GNU C++ 13.3.0 (`/usr/bin/c++`)
- CMake: Release, `TEAM_DIR_LIB` / install prefix = worktree `pimentao_verde_lib` (lib built from `2a7d845` `lib/`, not current dirty librcsc)
- Commands: `cmake -S lib -B lib/build_iso …` then `cmake -S . -B build_iso …` then `cmake --build`
- Warnings: preexisting `-Wreorder` / unused in librcsc and dribble; build succeeded
- ELF: `/tmp/pv_may20_candidate_20261004_102943/build_iso/src/sample_player`
- Size: 2818272
- SHA256: `eb29ecd61b41e3faf605a2c22ecd443974880efa87717917ebe8bb528fbc8c0a`
- Build ID: `714d56e18237a6f2a49e96e93716013e9a3de347`
- Settings in build tree: UseSmartShoot=true, UseShootSafe=false, UseSideAwareShootGoal=true
- Team name (start.sh): Rinobot-Team
- Protocol: player.conf version 18
