/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Written by Shengtuo Hu

   Copyright 2020 AFLplusplus Project. All rights reserved.

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

   A grammar-based custom mutator written for GSoC '20.

 */

#include <cstdlib>
#include <string>

#include "gtest/gtest.h"

#include "output_hashes.h"

using std::string;

static const char *kVar = "OUTPUT_HASHES";

// Return the value of OUTPUT_HASHES=value, and the text on stderr
static uint32_t size_from(const char *value, string *err) {

  setenv(kVar, value, 1);
  testing::internal::CaptureStderr();
  uint32_t size = output_hashes_size_from_env();
  *err = testing::internal::GetCapturedStderr();
  unsetenv(kVar);
  return size;

}

TEST(OutputHashes, SecondAddIsKnown) {

  output_hashes_t *hashes = output_hashes_create(64);
  ASSERT_NE(hashes, nullptr);
  uint64_t a = output_hash((const uint8_t *)"abc", 3);
  uint64_t b = output_hash((const uint8_t *)"abd", 3);
  EXPECT_NE(a, b);
  EXPECT_TRUE(output_hashes_add(hashes, a));
  EXPECT_FALSE(output_hashes_add(hashes, a));
  EXPECT_TRUE(output_hashes_add(hashes, b));
  EXPECT_FALSE(output_hashes_add(hashes, b));
  output_hashes_free(hashes);

}

TEST(OutputHashes, NewHashReplacesTheOldOneInItsSlot) {

  output_hashes_t *hashes = output_hashes_create(1);
  ASSERT_NE(hashes, nullptr);
  EXPECT_TRUE(output_hashes_add(hashes, 11));
  EXPECT_TRUE(output_hashes_add(hashes, 22));
  EXPECT_TRUE(output_hashes_add(hashes, 11));
  EXPECT_FALSE(output_hashes_add(hashes, 11));
  output_hashes_free(hashes);

}

TEST(OutputHashes, ZeroHashCountsAsOne) {

  output_hashes_t *hashes = output_hashes_create(8);
  ASSERT_NE(hashes, nullptr);
  EXPECT_TRUE(output_hashes_add(hashes, 0));
  EXPECT_FALSE(output_hashes_add(hashes, 1));
  EXPECT_NE(output_hash(nullptr, 0), 0u);
  output_hashes_free(hashes);

}

TEST(OutputHashes, SizeZeroGivesNoTable) {

  EXPECT_EQ(output_hashes_create(0), nullptr);
  output_hashes_free(nullptr);  // does nothing

}

TEST(OutputHashesEnv, Values) {

  string err;
  unsetenv(kVar);
  EXPECT_EQ(output_hashes_size_from_env(), OUTPUT_HASHES_DEFAULT);
  EXPECT_EQ(size_from("", &err), OUTPUT_HASHES_DEFAULT);
  EXPECT_EQ(err, "");
  EXPECT_EQ(size_from("0", &err), 0u);
  EXPECT_EQ(err, "");
  EXPECT_EQ(size_from("5", &err), 5u);
  EXPECT_EQ(err, "");
  EXPECT_EQ(size_from("268435456", &err), 268435456u);
  EXPECT_EQ(err, "");

  const string warning =
      "[grammar mutator] warning: OUTPUT_HASHES must be a whole number from 0 "
      "to 268435456. The mutator uses 1048576.\n";
  const char *values[] = {"268435457", "-1", "1e3", "abc", " 5", "4294967296"};
  for (const char *value : values) {

    EXPECT_EQ(size_from(value, &err), OUTPUT_HASHES_DEFAULT) << value;
    EXPECT_EQ(err, warning) << value;

  }

}
