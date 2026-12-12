Donor Snippets
===

The setting `DONOR_DIR` adds the subtrees of the files of a folder to the chunk store (see [Donor Files](chunk-store.md#donor-files)).
A small seed set holds few calls of the builtin functions of a target.
Donor snippets fill this gap: one small call for each builtin function that the target has.
The tool `grammar_mutator.donors.reflect` makes them.
It asks the target what it has (reflection), so it holds no list of the builtin names of a target.

```bash
uv run python -m grammar_mutator.donors.reflect javascript snippets-js \
  --cmd "stdbuf -oL /opt/harness/jerry-status shims.js {script}"
uv run python -m grammar_mutator.donors.reflect ruby snippets-ruby \
  --cmd "stdbuf -oL /opt/harness/mruby-status {script}"
```

The campaign option `--donor-snippets` runs the tool for each target and gives the folder to each mutator run (see [campaigns/README.md](campaigns/README.md#donor-snippets)).

![The donor snippet flow](images/donor-snippets-flow.svg)

## The Snippet Files

A snippet is one expression statement that holds its receiver, with no variable.
It ran with no error in the target.
For example:

```javascript
new Int16Array(8).join();
```

```ruby
Hash.new([1, 2, 3]).value?(-1)
```

The tool writes each snippet to its own file in the output folder, in the order of the candidates.
It makes three sets of snippets:

| Set | Languages | Files | Limit (default) |
|---|---|---|---|
| Calls of the builtins | JavaScript, Ruby | `00000.js`, `00001.js`, ... | `--limit` (6,000) |
| [Operators](#operator-snippets) | JavaScript | `operator-00000.js`, ... | `--operator-limit` (2,000) |
| [Calls with result texts](#result-texts-as-arguments) | JavaScript, Ruby | `text-00000.js`, ... | `--text-limit` (3,000) |

The Ruby files end in `.rb`.
The value 0 of `--operator-limit` or `--text-limit` turns that set off.
The tool also writes [summary.json](#the-summary).
Move `summary.json` out of the folder before you give the folder to `DONOR_DIR`, because the mutator reads each file of the folder.
The output folder must be empty or must not exist.
The tool writes only below this folder, and it uses no network.

## The Target

The target is a program that runs a script file and lets the script print.
Examples are a shell of the engine and the status harness of the campaign.
`--cmd` gives its command, with `{script}` in the place of the script file.
The target must write each line at once (for example with `stdbuf -oL`), so that its last line names the probe that stopped it.
It gets an empty standard input, so a function that reads it does not block.
The snippets also call the functions of a prelude file of the harness, for example `shims.js`.
The fuzzing runs load the same prelude, so these snippets run there too.

**Warning.** The script calls each function that it finds.
So the target must be an engine build in a sandbox, for example a fuzzing harness in a container, as the campaign does.
Do not use a full runtime on a host as the target, for example `node {script}`.
There, a candidate such as `process.kill(-1, 8)` stops all processes of the user, and the file system and the network are reachable.
To try the JavaScript script under node, use the wrapper of `tests/python/test_donor_reflect.py` (`NODE_WRAPPER`).
It gives the script only the builtins of the language and `print`.

## How the Script Finds the Calls

The scripts `reflect.js` and `reflect.rb` are data files of the Python package, next to `reflect.py`.
The header of each script gives its output lines.
Each script does these steps in the target:

1. It lists the global objects and functions (JavaScript), or the constants that are modules and classes (Ruby), in name order.
2. It finds up to 3 receivers for each constructor or class, with the values of the argument pool. Two receivers that are the same in effect count once.
3. It adds values to the argument pool from what it found, for example `8n`, a typed array, a Proxy, an iterator, or an enumerator. The fixed pool holds small values such as `8`, `"abc"`, and `[1, 2, 3]`.
4. It makes the candidates: each function and each method of each prototype or class, on each receiver, with each argument list. A getter, a setter, and a call with a block are candidates too.
5. It runs each candidate in a `try` or a `begin`/`rescue`, and prints the result.

A Ruby call with a block uses the block `{ |x| x }`, and its test stops an endless iterator after 10,000 calls.
The Ruby script writes an operator method as an operator expression, because the Ruby grammar cannot parse `send(:===, 0)`.
It skips a list of names that stop the program, block it, or reach outside it, for example `exit` and `IO`.
The JavaScript script has no such list, and the [restart rule](#the-restart-rule) leaves out a call that stops the target.

### Operator Snippets

The JavaScript script also makes one candidate for each operator form of the language with each value of the argument pool, for example `(8n) * (8n);`.
The forms include the unary, binary, logical, comparison, and assignment operators, the conditional operator, the spread, and the optional chain.
The group of an operator snippet for the [cut rule](#the-cut-rule) is its operator, for example `binary +`.
The tool does not know the grammar of the mutator, so it also writes snippets that the grammar cannot parse, for example with `&&=`.
The mutator gets no donor from such a file.
Ruby gets no operator snippets, because its operators are methods, and the calls have them.

### Result Texts as Arguments

A call that needs a special text, for example a date, gets an error with the pool value `"abc"`.
Other builtins write such texts, so the tool uses the text results of the calls as arguments:

1. **Collect.** Each kept call whose result is a text gives that text.
2. **Select.** A text counts if it has 1 to 100 printable ASCII characters, and if it is not `abc`. Each group keeps its first 3 different texts, and rounds over the groups take at most 300 texts.
3. **Evaluate again.** At least 1 second later, a new start runs the call of each selected text again. A text is used only if its call gives the same text again. This leaves out a text of the clock or with a memory address.
4. **Make the candidates.** Each function, constructor, method, and setter gets one candidate for each text, with the text as its only argument.
5. **Keep.** A candidate is kept if it runs with no error, and the same call with `"abc"` gives an error or another result. So a call that ignores its argument gives no snippet.

An example is `Date.parse("Thu Jan 01 1970 00:00:00 GMT+0000");`.
A text with a date changes from day to day, so the text snippets can be different on another day.

## The Restart Rule

A candidate can stop the target: a signal (`crash`, or `abort` for SIGABRT), the time limit (`timeout`), or an exit with no end line (`exit`).
So the tool runs the candidates in steps of 2,000, each step in a new start of the target.
`--timeout` (default 5 s) limits each start.
When the target stops, the tool does this:

1. If the last line is a probe (a search for a receiver or an arity), the tool skips this probe from now on.
2. Else it keeps the results of the step and runs the first candidate with no result alone.
3. If this candidate stops the target again, the tool leaves it out and counts its cause.
4. The next step starts after this candidate.

So one bad call loses the work of at most one step, plus one start of the target.
For example, `"abc".repeat("88888888")` makes JerryScript exit with an out-of-memory error, and the tool counts it as `exit`.
A slow step can reach the time limit just after a probe line.
So a probe goes to the skip list only at its second time-out.
A new skipped probe can change the numbers of the candidates, so the tool then starts again from candidate 0.
A longer `--timeout` prevents this on a busy machine.

The tool needs a deterministic target: each start must make the same probes and the same candidates.
It stops with a message and the exit status 1 if the target gives no usable result.
An example is 20 starts in a row with no progress.

## The Cut Rule

Each kept snippet with a new text counts once.
If more than `--limit` snippets remain, the tool cuts them by a fixed rule.
The operator snippets and the calls with texts use the same rule on their own, with `--operator-limit` and `--text-limit`.

- The snippets form groups by their key: the receiver expression and the member.
- Each group keeps at most *K* snippets, at the places floor(*i* × size / *K*) of the group.
- *K* is the largest value that gives `--limit` snippets or fewer in all.
- If the groups are more than `--limit`, *K* is 1, and the first `--limit` snippets stay.

The rule uses no time, no random numbers, and no order of a hash table.
So the same target and the same script give the same files with the same names on the same day.
A time-out depends on the speed of the machine, so a slow machine can leave out a slow candidate.

## The Summary

`summary.json` has these values.
The tool also prints them as `NAME=VALUE` lines.

| Value | Meaning |
|---|---|
| `language` | `javascript` or `ruby` |
| `candidates` | The number of call candidates |
| `snippets` | The number of snippet files of all three sets |
| `left_out` | The call candidates that are not snippets, for each cause. The causes are `error` (the call gave an error), `crash`, `abort`, `timeout`, `exit`, `duplicate` (the text of an earlier snippet), and `cut` |
| `probes_left_out` | The probes that stopped the target, by cause |
| `cut` | The limit of the calls, *K* (`per_group`, or `null` with no cut), and the number of groups |
| `pool` | The argument pool |
| `target_starts` | The number of starts of the target, for all sets |
| `seconds` | The time of the run |
| `operators` | The operator snippets, or `null` (Ruby, or `--operator-limit 0`). See below |
| `texts` | The calls with result texts, or `null` (`--text-limit 0`). See below |

`operators` and `texts` have these values:

| Value | Meaning |
|---|---|
| `candidates` | The number of candidates of the set |
| `kept` | The candidates that the script kept, before the duplicates and the cut |
| `snippets` | The number of snippet files of the set |
| `left_out` | The candidates that are not snippets, by cause, as for the calls. `texts` also has `no_change`: the text does not change the result, or the `"abc"` call gave two results |
| `probes_left_out` | The probes that stopped the target in this set, by cause |
| `cut` | The limit, *K*, and the number of groups of the set |
| `target_starts` | The starts of the target for this set (`texts`: with the second evaluation) |
| `collected` | Only `texts`: the kept calls with a text result |
| `selected` | Only `texts`: the selected texts |
| `unstable` | Only `texts`: the selected texts that the second evaluation left out |
| `used_texts`, `unstable_texts` | Only `texts`: the lists of the used texts and of the texts that the second evaluation left out |

In each set, `snippets` plus the sum of `left_out` is `candidates`.
The tool also prints the lines `operator_candidates`, `operator_kept`, `operator_snippets`, and `text_collected`, `text_selected`, `text_unstable`, `text_candidates`, `text_kept`, `text_snippets`.

## Limits

- Reflection finds only builtin functions and their receivers. It finds no syntax forms, such as classes, generators, or `async` functions. So the snippets add nothing to the code of the parser and the interpreter loop.
- A target without reflection (for example without `Object.getOwnPropertyNames`, or without `instance_methods`) gives few snippets.
- A call that needs a special argument that no builtin writes gives an error and is left out.
- A call with a text can stay by chance, for example when the clock changes between its calls. So two runs on the same day can differ in a few text snippets.
- An operator snippet has one operator. It does not reach code that needs a longer program, such as a Promise job or the garbage collector.
