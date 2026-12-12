#
# american fuzzy lop++ - grammar mutator
# --------------------------------------
#
# Written by Shengtuo Hu
#
# Copyright 2020 AFLplusplus Project. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at:
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# A grammar-based custom mutator written for GSoC '20.
#

# GoogleTest 1.17 and later need C++17
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Download and unpack googletest at configure time
configure_file(
  googletest-download/CMakeLists.txt.in
  googletest-download/CMakeLists.txt)
execute_process(
  COMMAND ${CMAKE_COMMAND} -G "${CMAKE_GENERATOR}" .
  RESULT_VARIABLE result
  WORKING_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/googletest-download)
if (result)
  message(FATAL_ERROR "CMake step for googletest failed: ${result}")
endif ()
execute_process(
  COMMAND ${CMAKE_COMMAND} --build .
  RESULT_VARIABLE result
  WORKING_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/googletest-download)
if (result)
  message(FATAL_ERROR "Build step for googletest failed: ${result}")
endif ()

# Prevent overriding the parent project's compiler/linker
# settings on Windows
set(gtest_force_shared_crt ON CACHE BOOL "" FORCE)

# Add googletest directly to our build. This defines
# the gtest and gtest_main targets.
add_subdirectory(
  ${CMAKE_CURRENT_BINARY_DIR}/googletest-src
  ${CMAKE_CURRENT_BINARY_DIR}/googletest-build
  EXCLUDE_FROM_ALL)

# The generated headers come before include/. A make build in the source
# folder writes include/f1_c_fuzz.h, maybe for another grammar.
include_directories(${CMAKE_BINARY_DIR}/f1/include ${CMAKE_SOURCE_DIR}/include)

# Test suite 1:
# run a custom mutator library, which generates test cases for a specific
# grammar
add_executable(test_alt_weights test_alt_weights.cpp)
target_link_libraries(test_alt_weights
  PRIVATE gtest_main
  PRIVATE grammarmutator)
add_test(
  NAME test_alt_weights
  COMMAND test_alt_weights)

add_executable(test_custom_mutator test_custom_mutator.cpp)
target_link_libraries(test_custom_mutator
  PRIVATE gtest_main
  PRIVATE grammarmutator)
target_include_directories(test_custom_mutator
  PRIVATE ${CMAKE_SOURCE_DIR}/third_party/rxi_map)
add_test(
  NAME test_custom_mutator
  COMMAND test_custom_mutator)

add_executable(test_donor_dir test_donor_dir.cpp)
target_link_libraries(test_donor_dir
  PRIVATE gtest_main
  PRIVATE grammarmutator)
target_include_directories(test_donor_dir
  PRIVATE ${CMAKE_SOURCE_DIR}/third_party/rxi_map)
add_test(
  NAME test_donor_dir
  COMMAND test_donor_dir)

# Test suite 2:
# test the tree APIs
add_executable(test_tree test_tree.cpp)
target_link_libraries(test_tree
  PRIVATE gtest_main
  PRIVATE grammarmutator)
# test_tree checks some cases only for one grammar, so it needs the name
target_compile_definitions(test_tree PRIVATE GRAMMAR_NAME="${GRAMMAR_FILENAME}")
add_test(
  NAME test_tree
  COMMAND test_tree)
if ("${GRAMMAR_FILE}" STREQUAL "${CMAKE_SOURCE_DIR}/grammars/ruby.json")
  message(STATUS "Enable testing on parsing 'testcases/array.rb' and 'testcases/ruby'")
  target_compile_definitions(test_tree
    PRIVATE ENABLE_PARSING_ARRAY_RB
    PRIVATE ARRAY_RB_PATH="${CMAKE_CURRENT_SOURCE_DIR}/testcases/array.rb"
    PRIVATE RUBY_CASES_DIR="${CMAKE_CURRENT_SOURCE_DIR}/testcases/ruby")
endif ()

# Test suite 3:
# test the tree mutation APIs
add_executable(test_tree_mutation test_tree_mutation.cpp)
target_link_libraries(test_tree_mutation
  PRIVATE gtest_main
  PRIVATE grammarmutator
  PRIVATE rxi_map)
target_include_directories(test_tree_mutation
  PRIVATE ${CMAKE_SOURCE_DIR}/third_party/rxi_map)
add_test(
  NAME test_tree_mutation
  COMMAND test_tree_mutation)

# Test suite 4:
# test the doubly linked list
add_executable(test_list test_list.cpp)
target_link_libraries(test_list
  PRIVATE gtest_main
  PRIVATE grammarmutator)
add_test(
  NAME test_list
  COMMAND test_list)

# Test suite 5:
# test the chunk store
add_executable(test_chunk_store test_chunk_store.cpp)
target_link_libraries(test_chunk_store
  PRIVATE gtest_main
  PRIVATE grammarmutator
  PRIVATE rxi_map)
target_include_directories(test_chunk_store
  PRIVATE ${CMAKE_SOURCE_DIR}/third_party/rxi_map)
add_test(
  NAME test_chunk_store
  COMMAND test_chunk_store)

# Test suite 6:
# test the tree trimming APIs
add_executable(test_tree_trimming test_tree_trimming.cpp)
target_link_libraries(test_tree_trimming
  PRIVATE gtest_main
  PRIVATE grammarmutator)
add_test(
  NAME test_tree_trimming
  COMMAND test_tree_trimming)

# Test suite 8:
# test the grammar_generator program (no empty and no repeated seeds)
add_executable(test_grammar_generator test_grammar_generator.cpp)
target_link_libraries(test_grammar_generator
  PRIVATE gtest_main)
target_compile_definitions(test_grammar_generator
  PRIVATE GRAMMAR_GENERATOR="$<TARGET_FILE:grammar_generator>")
add_dependencies(test_grammar_generator grammar_generator)
add_test(
  NAME test_grammar_generator
  COMMAND test_grammar_generator)

# Test suite 9:
# test the helper APIs in utils.c
add_executable(test_utils test_utils.cpp)
target_link_libraries(test_utils
  PRIVATE gtest_main
  PRIVATE grammarmutator)
add_test(
  NAME test_utils
  COMMAND test_utils)

# Test suite 10:
# test the adaptive parse budget
add_executable(test_parse_budget test_parse_budget.cpp)
target_link_libraries(test_parse_budget
  PRIVATE gtest_main
  PRIVATE grammarmutator)
add_test(
  NAME test_parse_budget
  COMMAND test_parse_budget)

# Test suite 11:
# test the statistics file of the mutator
add_executable(test_mutator_stats test_mutator_stats.cpp)
target_link_libraries(test_mutator_stats
  PRIVATE gtest_main
  PRIVATE grammarmutator)
target_include_directories(test_mutator_stats
  PRIVATE ${CMAKE_SOURCE_DIR}/third_party/rxi_map)
add_test(
  NAME test_mutator_stats
  COMMAND test_mutator_stats)

# Test suite: the status channel between a harness and the mutator
# The test starts status_reporter as a harness (fork and exec)
add_executable(status_reporter status_reporter.c)
target_include_directories(status_reporter
  PRIVATE ${CMAKE_SOURCE_DIR}/include)
add_executable(test_harness_status test_harness_status.cpp)
target_link_libraries(test_harness_status
  PRIVATE gtest_main
  PRIVATE grammarmutator)
target_include_directories(test_harness_status
  PRIVATE ${CMAKE_SOURCE_DIR}/third_party/rxi_map)
target_compile_definitions(test_harness_status
  PRIVATE STATUS_REPORTER="$<TARGET_FILE:status_reporter>")
add_dependencies(test_harness_status status_reporter)
add_test(
  NAME test_harness_status
  COMMAND test_harness_status)

# Test suite 12:
# test the state limit of the parse cache
add_executable(test_parse_cache test_parse_cache.cpp)
target_link_libraries(test_parse_cache
  PRIVATE gtest_main
  PRIVATE grammarmutator)
add_test(
  NAME test_parse_cache
  COMMAND test_parse_cache)

# Test suite 13:
# test the table of output hashes
add_executable(test_output_hashes test_output_hashes.cpp)
target_link_libraries(test_output_hashes
  PRIVATE gtest_main
  PRIVATE grammarmutator)
add_test(
  NAME test_output_hashes
  COMMAND test_output_hashes)

# Test suite: the weights of the fuzz stages
add_executable(test_stage_weights test_stage_weights.cpp)
target_link_libraries(test_stage_weights
  PRIVATE gtest_main
  PRIVATE grammarmutator)
add_test(
  NAME test_stage_weights
  COMMAND test_stage_weights)

# Test suite: the token texts and the token stage
add_executable(test_token_texts test_token_texts.cpp)
target_link_libraries(test_token_texts
  PRIVATE gtest_main
  PRIVATE grammarmutator)
add_test(
  NAME test_token_texts
  COMMAND test_token_texts)
target_include_directories(test_token_texts
  PRIVATE ${CMAKE_SOURCE_DIR}/third_party/rxi_map)

# Test suite 14:
# test the flat tree
add_executable(test_flat_tree test_flat_tree.cpp)
target_link_libraries(test_flat_tree
  PRIVATE gtest_main
  PRIVATE grammarmutator)
add_test(
  NAME test_flat_tree
  COMMAND test_flat_tree)
