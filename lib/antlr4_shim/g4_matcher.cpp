/*
   american fuzzy lop++ - grammar mutator
   --------------------------------------

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:

     http://www.apache.org/licenses/LICENSE-2.0

 */

/*
   The matcher: change the ANTLR parse tree of one input into a tree of the
   JSON grammar. g4_matcher_antlr.cpp runs the ANTLR lexer and parser.

   - Each parse tree node of a parser rule gets the key of that rule. Its
     children must match one alternative of the key, through the helper keys.
   - A token gets one leaf with the exact token text. A separator leaf gets
     the text between its token and the next token (whitespace, comments, and
     skipped tokens). The text before the first token goes to the lead leaf.
   - A break leaf takes the text after the token before it. That token then
     gets an empty separator leaf. Without such a token, the break leaf is
     empty.

   So the leaves of the tree give the exact bytes of the input. All leaf text
   comes from the input bytes. The matching and the tree building use
   explicit stacks, not recursion.
 */

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <memory>
#include <mutex>
#include <new>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

#include "antlr4-runtime.h"

#include "g4_matcher.h"
#include "g4_matcher_internal.h"

namespace g4 {

namespace {

// A token type that no token has
constexpr int64_t NO_TYPE = -2;
// A rule that has no key
constexpr int64_t NO_KEY = -1;

// Return true if key has an alternative of only a break symbol
bool has_break(const Grammar &grammar, uint32_t key) {

  const Key &k = grammar.keys[key];
  for (uint32_t a = 0; a < k.alternative_count; ++a) {

    const Alternative &alternative = k.alternatives[a];
    if (alternative.symbol_count == 1 &&
        alternative.symbols[0].kind == Kind::Break) {

      return true;

    }

  }

  return false;

}

// The token types and rules of the tables as numbers, for one grammar
struct Names {

  // For each key: the token type of a token key, or NO_TYPE
  std::vector<int64_t> token_type;
  // For each parser rule index: its key, or NO_KEY
  std::vector<int64_t> rule_key;
  // For each key: true if it has an alternative of only a break symbol
  std::vector<bool> has_break;

};

// Print one message about the names of the tables that the parser does not
// have. Without them, an input that uses such a name gives PARSE_NO_MATCH.
void report_missing_names(const std::vector<std::string> &missing) {

  constexpr size_t SHOWN = 5;
  std::string      list;
  for (size_t i = 0; i < missing.size() && i < SHOWN; ++i) {

    if (i) list += ", ";
    list += missing[i];

  }

  if (missing.size() > SHOWN) {

    list += ", and " + std::to_string(missing.size() - SHOWN) + " more";

  }

  std::fprintf(stderr,
               "[-] The .g4 parse tables do not agree with the ANTLR parser. "
               "The parser does not have these names: %s. An input that uses "
               "them gives PARSE_NO_MATCH. Make the tables and the parser "
               "from the same .g4 files.\n",
               list.c_str());

}

// Find the token type names (symbolic names) and the rule names of the tables
// in the parser. Do this once for each grammar. Report the names that the
// parser does not have, also once for each grammar.
const Names &names_of(const Grammar &grammar, const antlr4::Parser &parser) {

  static std::mutex                                                  mutex;
  static std::unordered_map<const Grammar *, std::unique_ptr<Names>> cache;

  std::lock_guard<std::mutex> lock(mutex);
  std::unique_ptr<Names>     &names = cache[&grammar];
  if (names) return *names;

  auto                                     made = std::make_unique<Names>();
  std::vector<std::string>                 missing;
  const antlr4::dfa::Vocabulary           &vocabulary = parser.getVocabulary();
  std::unordered_map<std::string, int64_t> types;
  for (size_t type = 0; type <= vocabulary.getMaxTokenType(); ++type) {

    std::string name(vocabulary.getSymbolicName(type));
    if (!name.empty()) types.emplace(name, static_cast<int64_t>(type));

  }

  made->token_type.assign(grammar.key_count, NO_TYPE);
  for (uint32_t k = 0; k < grammar.key_count; ++k) {

    const std::string_view name = grammar.keys[k].token_type;
    if (name.empty()) continue;
    auto found = types.find(std::string(name));
    if (found != types.end()) {

      made->token_type[k] = found->second;

    } else {

      missing.push_back("token type " + std::string(name));

    }

  }

  made->has_break.assign(grammar.key_count, false);
  for (uint32_t k = 0; k < grammar.key_count; ++k) {

    made->has_break[k] = has_break(grammar, k);

  }

  const std::vector<std::string> &rules = parser.getRuleNames();
  made->rule_key.assign(rules.size(), NO_KEY);
  for (uint32_t r = 0; r < grammar.parser_rule_count; ++r) {

    const ParserRule &rule = grammar.parser_rules[r];
    bool              found = false;
    for (size_t index = 0; index < rules.size(); ++index) {

      if (rules[index] == rule.name) {

        made->rule_key[index] = rule.key;
        found = true;

      }

    }

    if (!found) missing.push_back("rule " + std::string(rule.name));

  }

  if (!missing.empty()) report_missing_names(missing);
  names = std::move(made);
  return *names;

}

// -- matching ----------------------------------------------------------------

// A part of the input: the bytes from begin to end
struct Span {

  size_t begin;
  size_t end;

};

// A child of a parse tree node: a rule node or a visible token
struct Kid {

  // A rule node: its parse tree node. A token: nullptr.
  antlr4::tree::ParseTree *ctx;
  // A rule node: the key of its rule, or NO_KEY
  int64_t key;
  // A token: its token type. A rule node: NO_TYPE.
  int64_t type;
  // A token: its text, and the text after it up to the next visible token
  Span text;
  Span hidden;

};

// The events of a match. record_events copies them to the plan. Then
// build_tree changes them into nodes.
enum class Tag : uint8_t {

  Open,   // start a node of key, with the alternative n (the rule_id)
  Close,  // end n nodes. The events of a match have as many Close as Open.
  Leaf,   // a leaf with the bytes text[0, n)
  Token,  // a token node of key for the child n
  Ctx,    // a rule node for the child n. record_events changes n into the
          // id of the plan item that holds the events of the child.

};

struct Event {

  Tag         tag;
  uint32_t    key;
  size_t      n;
  const char *text;

};

// A frame of the match stack: a key, an alternative of it, the index of the
// next symbol, and the number of nodes to end with it
struct Frame {

  uint32_t key;
  uint32_t alternative;
  uint32_t symbol;
  size_t   closes;

};

// A choice point: the frames of the callers, the child position, the helper
// key to enter, and the number of nodes to end with its frame
struct Choice {

  std::vector<Frame> callers;
  size_t             child;
  uint32_t           helper;
  size_t             closes;

};

// The memo key of a choice point: the helper, the child position, and the
// key, alternative, and symbol of each caller frame
using Memo = std::vector<size_t>;

struct MemoHash {

  size_t operator()(const Memo &memo) const {

    size_t hash = memo.size();
    for (size_t value : memo) {

      hash ^= value + 0x9e3779b97f4a7c15ULL + (hash << 6) + (hash >> 2);

    }

    return hash;

  }

};

enum class Run { Fail, Done, Choice };

class Matcher {

 public:
  Matcher(const Grammar &grammar, const Names &names, const uint8_t *buf,
          Span leading)
      : grammar_(grammar), names_(names), buf_(buf), leading_(leading) {

  }

  // Match the children of a parse tree node against the alternatives of key.
  // Return true and keep the events of the first match in F1 order, or
  // return false. The search is depth first, with a stack, not recursion.
  // Each choice point enters a helper key. A choice point that comes back
  // with the same callers at the same position failed before (or is an empty
  // loop), so the search skips it. So each choice point runs at most once per
  // child position.
  // The break span is the text for a break symbol of key.
  bool match(uint32_t key, const std::vector<Kid> &kids, Span brk) {

    brk_ = brk;

    struct Entry {

      Choice   point;
      uint32_t next;  // the next alternative to try
      size_t   mark;  // the number of events before the choice point

    };

    std::unordered_set<Memo, MemoHash> visited;
    std::vector<Entry>                 choices;
    std::vector<Frame>                 stack;
    Choice                             point{{}, 0, key, 1};
    Run                                result = Run::Choice;
    events.clear();
    for (;;) {

      if (result == Run::Choice &&
          grammar_.keys[point.helper].alternative_count > 0) {

        Memo memo{point.helper, point.child};
        for (const Frame &frame : point.callers) {

          memo.insert(memo.end(), {frame.key, frame.alternative, frame.symbol});

        }

        if (visited.insert(std::move(memo)).second) {

          choices.push_back(Entry{std::move(point), 0, events.size()});

        }

      }

      // Try the next alternative of the newest choice point.
      while (!choices.empty() &&
             choices.back().next ==
                 grammar_.keys[choices.back().point.helper].alternative_count) {

        choices.pop_back();

      }

      if (choices.empty()) return false;
      Entry   &entry = choices.back();
      uint32_t alternative = entry.next++;
      events.resize(entry.mark);
      events.push_back(
          Event{Tag::Open, entry.point.helper, alternative, nullptr});
      stack = entry.point.callers;
      stack.push_back(
          Frame{entry.point.helper, alternative, 0, entry.point.closes});
      result = run(stack, entry.point.child, kids, point);
      if (result == Run::Done) return true;

    }

  }

  // The events of the last match
  std::vector<Event> events;

 private:
  // Match symbols from a stack of frames until the next choice point. Return
  // Run::Choice (and set point), Run::Done at the end of a match, or
  // Run::Fail.
  Run run(std::vector<Frame> &stack, size_t i, const std::vector<Kid> &kids,
          Choice &point) {

    while (!stack.empty()) {

      Frame             &frame = stack.back();
      const Alternative &alternative =
          grammar_.keys[frame.key].alternatives[frame.alternative];
      if (frame.symbol == alternative.symbol_count) {

        events.push_back(Event{Tag::Close, 0, frame.closes, nullptr});
        stack.pop_back();
        continue;

      }

      const uint32_t sym = frame.symbol;
      const Symbol  &symbol = alternative.symbols[sym];
      frame.symbol = sym + 1;
      const Kid *kid = i < kids.size() ? &kids[i] : nullptr;
      switch (symbol.kind) {

        case Kind::Token:
          // A token key is one token. Do not look into its alternatives.
          if (!kid || kid->ctx || kid->type != names_.token_type[symbol.key]) {

            return Run::Fail;

          }

          events.push_back(Event{Tag::Token, symbol.key, i, nullptr});
          ++i;
          break;

        case Kind::Rule:
          if (!kid || !kid->ctx || kid->key != symbol.key) return Run::Fail;
          events.push_back(Event{Tag::Ctx, 0, i, nullptr});
          ++i;
          break;

        case Kind::Literal: {

          uint32_t end = sym + 1;
          while (end < alternative.symbol_count &&
                 alternative.symbols[end].kind == Kind::LiteralCont) {

            ++end;

          }

          if (!kid || kid->ctx) return Run::Fail;
          // The token text must be all the pieces joined.
          size_t pos = kid->text.begin;
          for (uint32_t k = sym; k < end; ++k) {

            std::string_view piece = alternative.symbols[k].text;
            if (piece.size() > kid->text.end - pos ||
                (!piece.empty() &&
                 std::memcmp(buf_ + pos, piece.data(), piece.size()) != 0)) {

              return Run::Fail;

            }

            pos += piece.size();

          }

          if (pos != kid->text.end) return Run::Fail;
          for (uint32_t k = sym; k < end; ++k) {

            std::string_view piece = alternative.symbols[k].text;
            events.push_back(Event{Tag::Leaf, 0, piece.size(), piece.data()});

          }

          frame.symbol = end;
          ++i;
          break;

        }

        case Kind::Sep: {

          // The text after the token before the separator
          if (i == 0 || kids[i - 1].ctx) return Run::Fail;
          const Span &hidden = kids[i - 1].hidden;
          events.push_back(
              Event{Tag::Leaf, 0, hidden.end - hidden.begin,
                    reinterpret_cast<const char *>(buf_) + hidden.begin});
          break;

        }

        case Kind::Lead:
          events.push_back(
              Event{Tag::Leaf, 0, leading_.end - leading_.begin,
                    reinterpret_cast<const char *>(buf_) + leading_.begin});
          break;

        case Kind::Helper:
          if (sym + 1 == alternative.symbol_count) {

            // The last symbol: the frame of key ends with the helper.
            size_t closes = frame.closes;
            stack.pop_back();
            point = Choice{stack, i, symbol.key, closes + 1};

          } else {

            point = Choice{stack, i, symbol.key, 1};

          }

          return Run::Choice;

        case Kind::Break:
          if (!kids.empty()) return Run::Fail;
          events.push_back(
              Event{Tag::Leaf, 0, brk_.end - brk_.begin,
                    reinterpret_cast<const char *>(buf_) + brk_.begin});
          break;

        default:
          return Run::Fail;

      }

    }

    return i == kids.size() ? Run::Done : Run::Fail;

  }

  const Grammar &grammar_;
  const Names   &names_;
  const uint8_t *buf_;
  Span           leading_;
  // The break span of the current match call. It is valid only during one
  // call of match.
  Span           brk_{0, 0};

};

// -- tree building -----------------------------------------------------------

// A rule node to match. Its events are in `ops`, from `begin` to `end`.
struct Item {

  uint32_t                 key;
  antlr4::tree::ParseTree *ctx;
  size_t                   begin;
  size_t                   end;

};

// The events of all matches, and the rule nodes. The parent of an item
// gets its events first, but a flat tree needs the nodes of a subtree one
// after the other. So the matches run first and keep their events. Then
// build_tree walks the items in pre-order. A Token event keeps the span of
// its token in `text` and `n`. A Ctx event keeps the id of the item of the
// child in `n`.
// The plan keeps all events of a parse until build_tree runs. The memory is
// bounded by the number of events. Each path frees it, because the plan is
// a local object.
struct Plan {

  std::vector<Item>  items;
  std::vector<Event> ops;

};

// Keep the events of a match for the item `id`. A Ctx event makes a new
// item, and its id goes on the todo list.
void record_events(const std::vector<Event> &events, uint32_t id,
                   const std::vector<Kid> &kids, const uint8_t *buf,
                   Plan &plan, std::vector<uint32_t> &todo) {

  plan.items[id].begin = plan.ops.size();
  for (const Event &event : events) {

    Event op = event;
    if (event.tag == Tag::Token) {

      const Span &text = kids[event.n].text;
      op.text = reinterpret_cast<const char *>(buf + text.begin);
      op.n = text.end - text.begin;

    } else if (event.tag == Tag::Ctx) {

      const Kid &kid = kids[event.n];
      op.n = plan.items.size();
      op.key = static_cast<uint32_t>(kid.key);
      plan.items.push_back(
          Item{static_cast<uint32_t>(kid.key), kid.ctx, 0, 0});
      todo.push_back(static_cast<uint32_t>(op.n));

    }

    plan.ops.push_back(op);

  }

  plan.items[id].end = plan.ops.size();

}

// The position in the events of an item, and the number of its open nodes
struct Cursor {

  uint32_t item;
  size_t   pos;
  size_t   depth;

};

// Return the rule id of an item: the alternative of its first Open event
uint32_t item_rule(const Plan &plan, uint32_t id) {

  const Item &item = plan.items[id];
  if (item.begin < item.end && plan.ops[item.begin].tag == Tag::Open) {

    return static_cast<uint32_t>(plan.ops[item.begin].n);

  }

  return 0;

}

// Append a node to the flat tree. Throw std::bad_alloc if it fails.
uint32_t open_node(ftree_t &ft, const std::vector<uint32_t> &opens,
                   uint32_t type, uint32_t rule) {

  uint32_t i = ftree_open(&ft, opens.empty() ? FT_NONE : opens.back(), type,
                          rule);
  if (i == FT_NONE) throw std::bad_alloc();
  return i;

}

void leaf_node(ftree_t &ft, uint32_t parent, const void *text, size_t n) {

  if (ftree_leaf(&ft, parent, 0, 0, text, static_cast<uint32_t>(n)) ==
      FT_NONE) {

    throw std::bad_alloc();

  }

}

// Write the nodes of the plan to the flat tree in pre-order, with explicit
// stacks. The first Open event of an item is its node, which the Ctx event
// of its parent (or the root) has opened already.
void build_tree(const Grammar &grammar, const Plan &plan, ftree_t &ft) {

  std::vector<uint32_t> opens;
  std::vector<Cursor>   cursors;
  opens.push_back(open_node(ft, opens, grammar.start_key + 1,
                            item_rule(plan, 0)));
  cursors.push_back(Cursor{0, plan.items[0].begin, 0});
  while (!cursors.empty()) {

    Cursor &cursor = cursors.back();
    if (cursor.pos == plan.items[cursor.item].end) {

      cursors.pop_back();
      continue;

    }

    const Event &event = plan.ops[cursor.pos++];
    switch (event.tag) {

      case Tag::Open:
        if (cursor.depth > 0) {

          opens.push_back(
              open_node(ft, opens, event.key + 1,
                        static_cast<uint32_t>(event.n)));

        }

        ++cursor.depth;
        break;

      case Tag::Close:
        // The events are balanced, so `opens` is never empty here.
        for (size_t k = 0; k < event.n; ++k) {

          ftree_close(&ft, opens.back());
          opens.pop_back();

        }

        cursor.depth -= event.n;
        break;

      case Tag::Leaf:
        leaf_node(ft, opens.back(), event.text, event.n);
        break;

      case Tag::Token: {

        uint32_t token = open_node(ft, opens, event.key + 1, RULE_ID_UNKNOWN);
        leaf_node(ft, token, event.text, event.n);
        ftree_close(&ft, token);
        break;

      }

      case Tag::Ctx: {

        uint32_t child = static_cast<uint32_t>(event.n);
        opens.push_back(
            open_node(ft, opens, event.key + 1, item_rule(plan, child)));
        cursors.push_back(Cursor{child, plan.items[child].begin, 0});
        break;

      }

    }

  }

}

// Return true if the leaves of the flat tree give buf exactly
bool same_bytes(ftree_t &ft, const uint8_t *buf, size_t len) {

  uint8_t *out = nullptr;
  size_t   out_size = 0;
  size_t   out_len = 0;
  bool     ok = ftree_to_buf(&ft, &out, &out_size, &out_len);
  bool     same = ok && out_len == len &&
              (len == 0 || std::memcmp(out, buf, len) == 0);
  free(out);
  if (!ok) throw std::bad_alloc();
  return same;

}

struct TreeDeleter {

  void operator()(tree_t *tree) const {

    tree_free(tree);

  }

};

// Change the parse tree into a tree. Return nullptr if it does not match.
tree_t *make_tree(const Grammar &grammar, const Names &names,
                  antlr4::ParserRuleContext *root_ctx, const uint8_t *buf,
                  size_t len, const std::vector<size_t> &offsets,
                  size_t token_count) {

  // The visible tokens, in input order. The text between them comes from the
  // input, so it also has the skipped tokens.
  std::vector<antlr4::Token *>           tokens;
  std::vector<antlr4::tree::ParseTree *> walk{root_ctx};
  // The rule nodes that can take a break leaf, in tree order. A key with a
  // break alternative has no other alternative that matches empty children.
  // The converter (settle_line_breaks in g4_to_json.py) keeps it so. If a
  // table breaks this rule, the break span can go unused. Then same_bytes
  // rejects the input.
  std::vector<antlr4::ParserRuleContext *> breaks;
  auto rule_key = [&](antlr4::tree::ParseTree *ctx) {

    size_t rule = static_cast<antlr4::RuleContext *>(ctx)->getRuleIndex();
    return rule < names.rule_key.size() ? names.rule_key[rule] : NO_KEY;

  };
  while (!walk.empty()) {

    antlr4::tree::ParseTree *node = walk.back();
    walk.pop_back();
    if (node->getTreeType() == antlr4::tree::ParseTreeType::RULE) {

      int64_t key = rule_key(node);
      if (key >= 0 && names.has_break[key]) {

        bool only_eof = true;
        for (antlr4::tree::ParseTree *child : node->children) {

          if (child->getTreeType() == antlr4::tree::ParseTreeType::RULE ||
              static_cast<antlr4::tree::TerminalNode *>(child)
                      ->getSymbol()
                      ->getType() != antlr4::Token::EOF) {

            only_eof = false;
            break;

          }

        }

        if (only_eof) {

          breaks.push_back(static_cast<antlr4::ParserRuleContext *>(node));

        }

      }

      walk.insert(walk.end(), node->children.rbegin(), node->children.rend());

    } else {

      antlr4::Token *token =
          static_cast<antlr4::tree::TerminalNode *>(node)->getSymbol();
      if (token->getType() != antlr4::Token::EOF) tokens.push_back(token);

    }

  }

  // A lexer base class can make tokens with any positions. The tokens must
  // be in input order, must not overlap, and must be in the input. An empty
  // token is valid. The leaves take their bytes from the input at the token
  // positions. So a token that overlaps the token before it gives a leaf that
  // repeats bytes, and a token out of order gives a separator that ends
  // before it starts. Then the tree bytes cannot be the input bytes, so the
  // matcher rejects such tokens. One check finds both: a token must not start
  // before the end of the token before it.
  const size_t code_points = offsets.size() - 1;
  size_t       previous_end = 0;
  for (antlr4::Token *token : tokens) {

    size_t start = token->getStartIndex();
    size_t end = token->getStopIndex() + 1;  // 0 for an empty token at 0
    if (start < previous_end || end < start || end > code_points) {

      return nullptr;

    }

    previous_end = end;

  }

  Span leading{0, tokens.empty() ? len : offsets[tokens[0]->getStartIndex()]};
  // The text after each token, by token index
  std::vector<Span> hidden(token_count, Span{0, 0});
  for (size_t k = 0; k < tokens.size(); ++k) {

    size_t end =
        k + 1 < tokens.size() ? offsets[tokens[k + 1]->getStartIndex()] : len;
    hidden[tokens[k]->getTokenIndex()] =
        Span{offsets[tokens[k]->getStopIndex() + 1], end};

  }

  // A break leaf takes the text after the token before its rule node.
  std::unordered_map<antlr4::tree::ParseTree *, Span> break_span;
  for (antlr4::ParserRuleContext *ctx : breaks) {

    const size_t s = ctx->getStart()->getTokenIndex();
    auto         it = std::lower_bound(
        tokens.begin(), tokens.end(), s,
        [](antlr4::Token *token, size_t index) {

          return token->getTokenIndex() < index;

        });
    if (it == tokens.begin()) {

      break_span[ctx] = Span{0, 0};

    } else {

      Span &span = hidden[(*(it - 1))->getTokenIndex()];
      break_span[ctx] = span;
      span = Span{span.begin, span.begin};

    }

  }

  Plan                  plan;
  std::vector<uint32_t> todo{0};
  plan.items.push_back(Item{grammar.start_key, nullptr, 0, 0});
  std::vector<Kid> kids;
  Matcher          matcher(grammar, names, buf, leading);
  while (!todo.empty()) {

    uint32_t id = todo.back();
    todo.pop_back();
    const Item item = plan.items[id];
    kids.clear();
    if (!item.ctx) {

      // The root: one child, the start rule
      kids.push_back(
          Kid{root_ctx, rule_key(root_ctx), NO_TYPE, {0, 0}, {0, 0}});

    } else {

      for (antlr4::tree::ParseTree *child : item.ctx->children) {

        if (child->getTreeType() == antlr4::tree::ParseTreeType::RULE) {

          kids.push_back(Kid{child, rule_key(child), NO_TYPE, {0, 0}, {0, 0}});
          continue;

        }

        antlr4::Token *token =
            static_cast<antlr4::tree::TerminalNode *>(child)->getSymbol();
        if (token->getType() == antlr4::Token::EOF) continue;
        Span text{offsets[token->getStartIndex()],
                  offsets[token->getStopIndex() + 1]};
        kids.push_back(Kid{nullptr, NO_KEY,
                           static_cast<int64_t>(token->getType()), text,
                           hidden[token->getTokenIndex()]});

      }

    }

    Span brk{0, 0};
    auto found = break_span.find(item.ctx);
    if (found != break_span.end()) brk = found->second;
    if (!matcher.match(item.key, kids, brk)) return nullptr;
    record_events(matcher.events, id, kids, buf, plan, todo);

  }

  std::unique_ptr<tree_t, TreeDeleter> tree(tree_create());
  if (!tree) throw std::bad_alloc();
  build_tree(grammar, plan, tree->ft);
  // The leaves give the input bytes by construction. Check it, so that a
  // tree with other bytes never goes to the fuzzer.
  if (!same_bytes(tree->ft, buf, len)) return nullptr;
  return tree.release();

}

}  // namespace

namespace detail {

tree_t *match_tree(const Grammar &grammar, const antlr4::Parser &parser,
                   antlr4::ParserRuleContext *root_ctx, const uint8_t *buf,
                   size_t len, const std::vector<size_t> &offsets,
                   size_t token_count) {

  return make_tree(grammar, names_of(grammar, parser), root_ctx, buf, len,
                   offsets, token_count);

}

}  // namespace detail

}  // namespace g4
