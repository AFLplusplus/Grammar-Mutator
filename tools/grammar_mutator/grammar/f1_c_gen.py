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

#
# The original version of this file is borrowed from F1 fuzzer:
# https://github.com/vrthra/F1
#
# We have made lots of changes to this file to satisfy our requirements.
#

import json
import os
import random
import sys

from grammar_mutator.grammar.alternatives import alternative_text
from grammar_mutator.grammar.f1_common import LimitFuzzer
from grammar_mutator.grammar.g4_c_gen import GrammarError, c_string_body, cpp_string, token_keys_of
from grammar_mutator.grammar.tree_file import FT_NONE, TERM_ID, Node, flat_records


def bytes_to_c_str(data: bytes):
    return "".join([f"\\x{x:02X}" for x in data])


def fnode_init(rec) -> str:
    """Return the C initializer of one flat record (fnode_t)."""
    parent = "FT_NONE" if rec[3] == FT_NONE else f"{rec[3]}u"
    return f"{{{rec[0]}u, {rec[1]}u, {rec[2]}u, {parent}, {rec[4]}u, {rec[5]}u, 0}}"


class PooledFuzzer(LimitFuzzer):
    def __init__(self, grammar):
        super().__init__(grammar)
        self.c_grammar = self.cheap_grammar()
        self.c_grammar_keys = list(self.c_grammar.keys())

        self.MAX_SAMPLE = 255

        # reorder our grammar rules by cost.
        for k in self.grammar_keys:
            self.grammar[k] = [r for (i, r) in self.cost[k]]
        self.ordered_grammar = True

        self.pool_of_trees = self.completion_trees()

    def cheap_grammar(self):
        new_grammar = {}
        for k in self.grammar_keys:
            crules = self.cost[k]
            min_cost = crules[0][0]
            new_grammar[k] = [r for c, r in crules if c == min_cost]
            assert len(new_grammar[k]) > 0
        return new_grammar

    def k_to_id(self, k):
        return self.grammar_keys.index(k) + 1

    def get_trees_for_key(self, grammar, key="<start>"):
        """
        For one key, generate a list of possible trees (one for each rule,
        downsampled to self.MAX_SAMPLE).
        """
        # If this is a terminal node, just put in the one node:
        if key not in grammar:
            return [Node(TERM_ID, 0, key)]

        # Enumerate the rules so we know how many there are and so we
        # can match rule IDs correctly:
        all_rules = list(enumerate(grammar[key]))

        # Generate trees for up to MAX_SAMPLE of them.
        # Each selected rule generates a list of trees (the subnodes of the rule), so this returns a list of lists.
        downsampled_rules = random.sample(all_rules, min(self.MAX_SAMPLE, len(all_rules)))
        return [
            tree for rule_id, rule in downsampled_rules for tree in self.get_trees_for_rule(grammar, key, rule_id, rule)
        ]

    def get_trees_for_rule(self, grammar, key, rule_id, rule):
        """
        For each subnode of a rule, generate a list of all possible trees.
        """
        assert grammar[key][rule_id] == rule
        # Make a list of possible child trees for each subnode of this rule (each will be maximum of MAX_SAMPLE long)
        # This is a list of lists, one list for each subnode.
        subnode_possibilities = [self.get_trees_for_key(grammar, key) for key in rule]

        # We want to randomly choose one option for each subnode to create a valid tree,
        # and we want a maximum of MAX_SAMPLE total trees:
        max_possible_trees = 1
        for subnode in subnode_possibilities:
            max_possible_trees *= len(subnode)

        # Clamp the possibilities to something sane:
        chosen_trees = min(max_possible_trees, self.MAX_SAMPLE)

        def random_product(*args, repeat=1):
            """Pick ONE option from the equivalent of itertools.product()"""
            pools = [tuple(pool) for pool in args] * repeat
            return tuple(map(random.choice, pools))

        # Select chosen_trees number of random valid sets of subnodes, and return a tree for each
        return [
            Node(self.k_to_id(key), rule_id, "", list(subnodes))
            for subnodes in (random_product(*subnode_possibilities) for _ in range(chosen_trees))
        ]

    def completion_trees(self):
        return {k: self.get_trees_for_key(self.c_grammar, k) for k in self.c_grammar_keys}


# not clear what is the fastest: + or ''.join
# https://stackoverflow.com/questions/1316887/what-is-the-most-efficient-string-concatenation-method-in-python
class PyCompiledFuzzer(PooledFuzzer):
    def add_indent(self, string, indent):
        return "\n".join([indent + i for i in string.split("\n")])

    # used for escaping inside strings
    def esc(self, t):
        t = t.replace("\\", "\\\\")
        t = t.replace("\n", "\\n")
        t = t.replace("\r", "\\r")
        t = t.replace("\t", "\\t")
        t = t.replace("\b", "\\b")
        t = t.replace("\v", "\\v")
        return t.replace('"', '\\"')

    def k_to_s(self, k):
        return k[1:-1].replace("-", "_")


class CFuzzer(PyCompiledFuzzer):
    def __init__(self, grammar, token_keys=()):
        super().__init__(grammar)
        assert self.ordered_grammar
        # The token keys of a .g4 grammar (the parse map). A JSON grammar has
        # none.
        self.token_keys = set(token_keys)
        unknown = sorted(self.token_keys - set(self.grammar_keys))
        if unknown:
            msg = f"the token key {unknown[0]} is not a key"
            raise GrammarError(msg)

    def gen_rule_src(self, rule, min_rule_cost):
        res = []
        nkeys = len([token for token in rule if token in self.grammar])
        res.append(f"remaining_len = max_len - {min_rule_cost};")
        for token in rule:
            if token in self.grammar:
                res.append(f"subnode_max_len = get_random_len({nkeys}, remaining_len);")
                nkeys -= 1
                res.append(f"subnode_max_len += {self.key_cost[token]};")
                res.append(f"remaining_len += {self.key_cost[token]};")
                name = self.k_to_s(token)
                res.append(
                    f"gen_child(gen_node_{name}, NODE_{name.upper()}, t, node, subnode_max_len, &subnode_consumed);"
                )
                res.append("remaining_len -= subnode_consumed;")
                res.append("*consumed += subnode_consumed;")
            else:
                # The UTF-8 bytes of the terminal, as in the minimal trees and
                # the tree files. The length and the length budget (*consumed
                # and the costs) count the bytes.
                body, length = c_string_body(token)
                res.append(f'ftree_leaf(t, node, NODE_TERM__, 0, "{body}", {length});')
                res.append(f"*consumed += {length};")
        return "\n    ".join(res)

    def gen_num_candidate_rules(self, k):
        min_rule_sizes = []
        num_min_rules = []
        for min_rule_size, _ in self.cost[k]:
            if min_rule_size not in min_rule_sizes:
                min_rule_sizes.append(min_rule_size)
                num_min_rules.append(0)
            num_min_rules[-1] += 1

        res = []
        num_candidate_rules = 0
        min_rule_sizes = min_rule_sizes[1:]
        for i, min_rule_size in enumerate(min_rule_sizes):
            num_candidate_rules += num_min_rules[i]
            if i == 0:
                res.append(f"if (max_len < {min_rule_size}) {{")
            else:
                res.append(f"}} else if (max_len < {min_rule_size}) {{")
            res.append(f"  rules_that_fit = {num_candidate_rules};")

        num_candidate_rules += num_min_rules[-1]
        if len(num_min_rules) == 1:
            res.append(f"rules_that_fit = {num_candidate_rules};")
        else:
            res.append("} else {")
            res.append(f"  rules_that_fit = {num_candidate_rules};")
            res.append("}")
        return "\n    ".join(res)

    def gen_alt_src_ser_tree(self, k):
        rules = self.grammar[k]
        cheap_trees = self.pool_of_trees[k]
        min_cost = self.cost[k][0][0]
        name = self.k_to_s(k)
        kid = self.k_to_id(k)
        result = []
        # A minimal tree also sets *consumed to the length of its text. A
        # token text above its limit, or a forced rule above its limit (with
        # REGEN_SIZE_FACTOR), gives a negative limit to the next children.
        # Each of them then gets a minimal tree.
        result.append(
            f"""
uint32_t gen_node_{name}(ftree_t *t, uint32_t parent, int max_len,
                           int *consumed, int rule_index) {{
  uint32_t node = FT_NONE;
  int val;

{self.token_hook_src(k)}
  if (max_len < {min_cost}) {{
    val = map_rand({len(cheap_trees)});
    *consumed = (int)pool_vals_len_k{kid}[val];
    return ftree_append_records(t, parent, pool_nodes_k{kid}[val],
                                pool_n_k{kid}[val],
                                (const uint8_t *)pool_vals_k{kid}[val],
                                pool_vals_len_k{kid}[val]);
  }}

  if (rule_index < 0 || rule_index >= {len(rules)}) {{
    int rules_that_fit = 0;
    {self.gen_num_candidate_rules(k)}

    val = alt_weights_pick({kid}, rules_that_fit);
  }} else {{
    val = rule_index;
  }}

  node = ftree_open(t, parent, NODE_{name.upper()}, val);
  if (node == FT_NONE) return FT_NONE;

  *consumed = 0;
  int __attribute__((unused)) remaining_len = 0;
  int __attribute__((unused)) subnode_max_len = 0;
  int __attribute__((unused)) subnode_consumed = 0;

  switch(val) {{"""
        )

        for i, rule in enumerate(rules):
            result.append(
                f"""
  case {i}:
    {self.gen_rule_src(rule, self.cost[k][i][0])}
    break;"""
            )

        result.append("""
  }

  ftree_close(t, node);
  return node;
}""")
        return "\n".join(result)

    def token_hook_src(self, k):
        # The generator of a token key gives the node to the token hook first,
        # if the caller did not fix the rule
        if k not in self.token_keys:
            return ""
        name = self.k_to_s(k)
        return f"""
  if (gen_token_hook && rule_index < 0) {{
    node = gen_token_hook(t, parent, NODE_{name.upper()}, consumed);
    if (node != FT_NONE) return node;
  }}"""

    def ser_tree_pool_defs(self):
        # Each minimal tree as static flat records and value bytes. The
        # generated function appends one with ftree_append_records. The names
        # use the number of the key, because two key names can give the same
        # C name (for example "<a>" tree 1 and "<a-1>"). Trees with the same
        # records share one array; the value bytes stay apart for each tree.
        result = []
        shared = {}
        for k in self.grammar_keys:
            kid = self.k_to_id(k)
            cheap_trees = self.pool_of_trees[k]
            counts, vals_c, vals_len, names = [], [], [], []
            for tree in cheap_trees:
                records, vals = flat_records(tree)
                inits = ", ".join(fnode_init(rec) for rec in records)
                if inits not in shared:
                    shared[inits] = f"pool_r{len(shared)}"
                    result.append(f"static const fnode_t {shared[inits]}[] = {{{inits}}};")
                names.append(shared[inits])
                counts.append(f"{len(records)}u")
                vals_c.append(f'"{bytes_to_c_str(vals)}"')
                vals_len.append(f"{len(vals)}u")
            result.append(f"static const fnode_t *const pool_nodes_k{kid}[] = {{{', '.join(names)}}};")
            result.append(f"static const uint32_t pool_n_k{kid}[] = {{{', '.join(counts)}}};")
            result.append(f"static const char *const pool_vals_k{kid}[] = {{{', '.join(vals_c)}}};")
            result.append(f"static const uint32_t pool_vals_len_k{kid}[] = {{{', '.join(vals_len)}}};")
        return "\n".join(result)

    def fuzz_fn_decs(self):
        result = [
            f"""uint32_t gen_node_{self.k_to_s(k)}(ftree_t *t, uint32_t parent, int max_len,
                           int *consumed, int rule_index);"""
            for k in self.grammar_keys
        ]
        return "\n".join(result)

    def fuzz_fn_defs(self):
        # The functions build each tree with the minimal trees (pool_*)
        result = [self.gen_alt_src_ser_tree(key) for key in self.grammar]
        return "\n".join(result)

    def node_type_decs(self):
        result = """
enum node_type {
  NODE_TERM__ = 0,
  %s
};"""
        node_types = [f"NODE_{self.k_to_s(k).upper()}," for k in self.grammar_keys]
        return result % ("\n  ".join(node_types))

    def fuzz_fn_array_defs(self):
        result = """
gen_func_t gen_funcs[%d] = {
  NULL,
  %s
};"""
        fuzz_fn_names = [f"gen_node_{self.k_to_s(k)}," for k in self.grammar_keys]
        return result % (len(self.grammar_keys) + 1, "\n  ".join(fuzz_fn_names))

    def node_type_str_defs(self):
        result = """
const char *node_type_str(int node_type) {
  switch (node_type) {
  case 0: return "NODE_TERM__";
  %s
  default: return "";
  }
}"""
        node_type_strs = [f'case {self.k_to_id(k)}: return "NODE_{self.k_to_s(k).upper()}";' for k in self.grammar_keys]
        return result % ("\n  ".join(node_type_strs))

    def node_cost_array_defs(self):
        result = """
size_t node_min_lens[%d] = {
  0,
  %s
};"""
        node_min_lens = [f"{self.cost[k][0][0]}," for k in self.grammar_keys]
        return result % (len(self.grammar_keys) + 1, "\n  ".join(node_min_lens))

    def node_num_rules_array_defs(self):
        result = """
size_t node_num_rules[%d] = {
  0,
  %s
};"""
        node_num_rules = [f"{len(self.grammar[k])}," for k in self.grammar_keys]
        return result % (len(self.grammar_keys) + 1, "\n  ".join(node_num_rules))

    def token_table_defs(self):
        flags = ", ".join("1" if k in self.token_keys else "0" for k in self.grammar_keys)
        return f"const uint8_t node_type_is_token[{len(self.grammar_keys) + 1}] = {{0, {flags}}};"

    def alt_key_defs(self):
        # The keys of the alternative weights (alt_weights.h): the JSON key of
        # each node type, and the text of each rule (alternative_text) in rule
        # id order. cpp_string gives a {text, length} initializer, which is
        # also good C.
        result = [
            f"static const alt_text_t node_rule_texts_k{self.k_to_id(k)}[] = {{"
            f"{', '.join(cpp_string(alternative_text(rule, self.grammar)) for rule in self.grammar[k])}}};"
            for k in self.grammar_keys
        ]
        keys = ", ".join(cpp_string(k) for k in self.grammar_keys)
        result.append(f"const alt_text_t node_type_keys[{len(self.grammar_keys) + 1}] = {{{{NULL, 0}}, {keys}}};")
        texts = ", ".join(f"node_rule_texts_k{self.k_to_id(k)}" for k in self.grammar_keys)
        result.append(f"const alt_text_t *const node_rule_texts[{len(self.grammar_keys) + 1}] = {{NULL, {texts}}};")
        return "\n".join(result)

    def gen_fuzz_hdr(self):
        hdr_content = """
#ifndef __F1_C_FUZZ_H__
#define __F1_C_FUZZ_H__

#include <stdint.h>

#include "alt_weights.h"
#include "flat_tree.h"
#include "tree.h"

#ifdef __cplusplus
extern "C" {
#endif

%(fuzz_fn_decs)s

tree_t *gen_init__(int max_len);

%(node_type_decs)s
const char *node_type_str(int node_type);

// A generated function ignores the index that a child call gives. The caller
// of the root call checks `t->oom` once at the end.
typedef uint32_t (*gen_func_t)(ftree_t *t, uint32_t parent, int max_len,
                               int *consumed, int rule_index);
extern gen_func_t gen_funcs[%(num_nodes)d];

// The hook of the child calls. If it is not NULL, a generated function calls
// it for each non-terminal child, before the generator of the child. A hook
// that adds a subtree of the type `type` under `parent` sets `*consumed` to
// the length of its text and returns true. If it returns false, the generator
// builds the child. The default is NULL.
typedef bool (*gen_child_hook_t)(ftree_t *t, uint32_t parent, uint32_t type,
                                 int max_len, int *consumed);
extern gen_child_hook_t gen_child_hook;

// 1 for a node type that is a token key of a .g4 grammar, else 0. A JSON
// grammar has no token key.
extern const uint8_t node_type_is_token[%(num_nodes)d];

// The token hook. If it is not NULL, the generated function of a token key
// calls it first, unless the caller gives a rule. A hook that adds a node of
// the type `type` under `parent` sets `*consumed` to the length of its text
// and returns the node. If it returns FT_NONE, the generator builds the node.
// The default is NULL.
typedef uint32_t (*gen_token_hook_t)(ftree_t *t, uint32_t parent,
                                     uint32_t type, int *consumed);
extern gen_token_hook_t gen_token_hook;
extern size_t node_min_lens[%(num_nodes)d];
extern size_t node_num_rules[%(num_nodes)d];
// The keys of the alternative weights: the JSON key of each node type, and the
// text of each rule (node_rule_texts[type][rule_id])
extern const alt_text_t node_type_keys[%(num_nodes)d];
extern const alt_text_t *const node_rule_texts[%(num_nodes)d];

#ifdef __cplusplus
}
#endif

#endif"""

        params = {
            "fuzz_fn_decs": self.fuzz_fn_decs(),
            "node_type_decs": self.node_type_decs(),
            "num_nodes": len(self.grammar_keys) + 1,
        }

        return hdr_content % params

    def gen_fuzz_src(self):
        src_content = """
#include <stdlib.h>
#include <string.h>

#include "flat_tree.h"
#include "tree.h"
#include "f1_c_fuzz.h"
#include "utils.h"

static inline int map_rand(int v) {
  return random_below(v);
}

static int get_random_len(int num_subnodes, int total_remaining_len) {
  int ret = total_remaining_len;
  // A token text, or a forced rule above the limit (a rules step with
  // REGEN_SIZE_FACTOR), can use more than its budget. The children then get
  // their smallest trees, with no draw.
  if (total_remaining_len < 0) return ret;
  int temp = 0;
  for (int i = 0; i < num_subnodes - 1; ++i) {
    temp = map_rand(total_remaining_len + 1);
    if (temp < ret) ret = temp;
  }
  return ret;
}

gen_child_hook_t gen_child_hook = NULL;
gen_token_hook_t gen_token_hook = NULL;

// Add a non-terminal child of the type `type` under `parent`. The hook adds
// it, or else the generator `gen` builds it.
static inline void gen_child(gen_func_t gen, uint32_t type, ftree_t *t,
                             uint32_t parent, int max_len, int *consumed) {
  if (gen_child_hook && gen_child_hook(t, parent, type, max_len, consumed))
    return;
  gen(t, parent, max_len, consumed, -1);
}
%(node_type_str_defs)s
%(ser_tree_pool_defs)s
%(fuzz_fn_defs)s
%(fuzz_fn_array_defs)s
%(node_cost_array_defs)s
%(node_num_rules_array_defs)s
%(token_table_defs)s
%(alt_key_defs)s

tree_t *gen_init__(int max_len) {
  tree_t *tree = tree_create();
  if (!tree) return NULL;
  int consumed = 0;
  if (gen_funcs[1](&tree->ft, FT_NONE, max_len, &consumed, -1) == FT_NONE ||
      tree->ft.oom) {
    tree_free(tree);
    return NULL;
  }
  return tree;
}"""

        params = {
            "ser_tree_pool_defs": self.ser_tree_pool_defs(),
            "fuzz_fn_defs": self.fuzz_fn_defs(),
            "fuzz_fn_array_defs": self.fuzz_fn_array_defs(),
            "node_type_str_defs": self.node_type_str_defs(),
            "node_cost_array_defs": self.node_cost_array_defs(),
            "node_num_rules_array_defs": self.node_num_rules_array_defs(),
            "token_table_defs": self.token_table_defs(),
            "alt_key_defs": self.alt_key_defs(),
        }

        return src_content % params

    def fuzz_src(self):
        return self.gen_fuzz_hdr(), self.gen_fuzz_src()


def main(grammar, root_dir, token_keys=()):
    random.seed(0)  # Fixed seed

    c_grammar = grammar

    hdr_path = os.path.join(root_dir, "include/f1_c_fuzz.h")
    src_path = os.path.join(root_dir, "src/f1_c_fuzz.c")
    fuzz_hdr, fuzz_src = CFuzzer(c_grammar, token_keys).fuzz_src()
    with open(hdr_path, "w") as f:
        print(fuzz_hdr, file=f)
    with open(src_path, "w") as f:
        print(fuzz_src, file=f)


def cli(argv):
    """Run the command. The parse map of a .g4 build gives the token keys."""
    if len(argv) not in (2, 3):
        print(sys.argv[0] + " </path/to/grammar/file> </path/to/output/dir> [</path/to/parse/map>]")
        return 1

    with open(argv[0]) as fp:
        grammar = json.load(fp)
    token_keys = []
    if len(argv) == 3:
        with open(argv[2]) as fp:
            token_keys = token_keys_of(json.load(fp))
    main(grammar, argv[1], token_keys)
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
