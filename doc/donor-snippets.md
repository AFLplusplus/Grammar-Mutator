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

## What a Snippet Is

A snippet is one expression statement that holds its receiver, with no variable.
It ran with no error in the target.
For example:

```javascript
new Int16Array(8).join();
```

```ruby
Hash.new([1, 2, 3]).value?(-1)
```

The tool writes each snippet to its own file in the output folder (`00000.js`, `00001.js`, and so on), in the order of the candidates.
It also writes `summary.json`.
Move `summary.json` out of the folder before you give the folder to `DONOR_DIR`, because the mutator reads each file of the folder.
The output folder must be empty or must not exist.
The tool writes only below this folder, and it uses no network.

## The Reflection Scripts

The scripts `reflect.js` and `reflect.rb` are data files of the Python package, next to `reflect.py`.
The tool puts three lines before the script and runs the result in the target.
The script finds the calls and tests each one in the target:

1. It lists the global objects and functions (JavaScript) or the constants that are modules and classes (Ruby), in name order.
2. It finds up to 3 receivers for each constructor or class. It tries the values of the argument pool, `new C(8)`, `new C([1, 2, 3])`, `new C("abc")`, and `new C()`.
It also tries calls with argument lists of the length of the constructor, and the static functions of the constructor. Two receivers that are the same in effect count once. JavaScript compares the type, `String(x)`, the number of own keys, and `length`, `byteLength`, and `size`. Ruby compares the class and `inspect`.
3. It adds values to the argument pool from what it found (see below).
4. It makes the candidates: each function and each method of each prototype or class, on each receiver, with each argument list. A getter and a setter (JavaScript), and a call with a block (Ruby), are candidates too.
5. It runs each candidate in a `try` or a `begin`/`rescue`, and prints the result.

The fixed argument pool of JavaScript is `0 1 -1 8 3.5 "abc" [1, 2, 3] {a: 1}`, a function, `null`, and `undefined`.
The fixed argument pool of Ruby has the first 8 values of the JavaScript pool, and also `:abc`, `(1..3)`, `nil`, `true`, `false`, and a proc.
The pool grows from the receivers:

- JavaScript: a primitive of a new type, an indexed object of a prototype that no global has, a Proxy, and an iterator.
  Examples of a primitive are `8n` and `Symbol(8)`. The indexed object is a typed array.
  The Proxy comes from a global function without `prototype` that `new F(target, handler)` accepts. Its handler forwards each trap to the function of the same name of a global object, if the proxy calls at least 3 of them.
  The iterator comes from a method with a symbol key and no arguments, whose result has a `next` function. The methods of each new iterator prototype become candidates too.
- Ruby: an integer of more than 64 bits, an enumerator, and the first receiver of each class with a module of the array literal.
  The enumerator is the result of the first method of the array literal that gives a new class with `next`.
  An example of a receiver of a class with such a module is `Set.new([1, 2, 3])`.

A function of length *n* gets the empty list and one list of *n* arguments for each pool value (at most 4 arguments).
A function of length 0 (JavaScript), or a method of arity -1 (Ruby, all C methods of mruby), can take any count.
So it gets lists of 1 and of 2 arguments.

A Ruby call with a block uses the block `{ |x| x }` in the snippet.
The test runs it with a block that raises an error after 10,000 calls, so an endless iterator stops as an error.
The Ruby script writes an operator method as an operator expression (`(1..3) === (8)`, `-(1)`), and a setter as an assignment.
It does not write a call through `send` with an operator symbol, because the Ruby grammar of the mutator cannot parse `send(:===, 0)`.
It does not call a method whose name is a keyword of the language.

The Ruby script holds a short list of language names that stop the program, block it, or reach outside it.
It does not call methods with these names, and it does not use these constants:

| Kind | Names |
|---|---|
| Methods | `exit exit! abort sleep kill daemon fork _fork spawn exec system` `` ` `` `syscall trap select gets readline readlines open sysopen popen pipe read write binread binwrite foreach require require_relative load autoload delete unlink rename mkdir rmdir chdir chroot chmod chown lchmod lchown symlink link truncate umask utime mkfifo flock getaddrinfo` |
| Constants | `Addrinfo Dir`, and each class with `IO` in its ancestors |

The JavaScript script has no such list.
It leaves out only its own output function.
A call that stops the target is left out by the restart rule (see below).

**Warning.** The script calls each function that it finds, with the values of the pool.
So the target must be an engine build in a sandbox, for example a fuzzing harness in a container, as the campaign does.
Do not use a full runtime on a host as the target, for example `node {script}`.
There, a candidate such as `process.kill(-1, 8)` stops all processes of the user.
The functions of the file system and of the network are reachable too.
To try the JavaScript script under node, use the wrapper of `tests/python/test_donor_reflect.py` (`NODE_WRAPPER`).
It runs the script in a new `vm` context that has only the builtins of the language and `print`.

The snippets hold calls of each function that the target has when the script runs.
This includes the functions that a prelude file of the harness defines, for example `shims.js` of the JavaScript harness.
The fuzzing runs load the same prelude, so these snippets run there too.

## The Output Lines

The script writes its results to standard output, one line each:

| Line | Meaning |
|---|---|
| `@@PROBE <json>` | A probe starts: a receiver code, or a label such as `arity Array#map` |
| `@@POOL <json>` | The argument pool |
| `@@TRY <i> <json> <json>` | Candidate *i* starts: its code and its group key |
| `@@KEEP <i>` | Candidate *i* ran with no error |
| `@@THROW <i>` | Candidate *i* gave an error |
| `@@CANDIDATES <n>` | The number of candidates, after the last one |
| `@@DONE` | The end of the script |

A line can start with other text, because a candidate can print text with no newline.
The status result of a harness does not matter (see [harness-status.md](harness-status.md)).
So any target that runs a script file and lets the script print works.
Examples are a shell of the engine and the status harness of the campaign.
The target gets an empty standard input, so a function that reads it does not block.
The target must write each line at once, for example with `stdbuf -oL`.

## The Restart Rule

The lines before the script give the first candidate and the end of the step (`REFLECT_FROM`, `REFLECT_TO`), and the probes to skip (`REFLECT_SKIP`).
The first start only counts the candidates: the script makes each candidate, tests none, and prints `@@CANDIDATES`.
Then the candidates run in steps of 2,000.
Each start has the time limit `--timeout` (default 5 s).
A step ends well if the target prints `@@DONE`, exits with code 0, and gives a result for each candidate of the step.

Otherwise, the target stopped: a signal (`crash`, or `abort` for SIGABRT), the time limit (`timeout`), or an exit with no end line (`exit`).
The tool then does this:

1. If the last line is `@@PROBE`, the probe stopped the target. The tool adds it to the skip list and counts the candidates again. A skipped probe gives no receiver, or the arity -1.
2. A slow step can reach the time limit just after a probe line. So a probe goes to the skip list only at its second time-out.
   Two more time-outs only start the target again.
   One is a time-out of a start that counts the candidates.
   The other is a time-out of a start of one candidate, after the pool line and before that candidate.
   A time-out of such a start with no line at all leaves the candidate out as `timeout`.
3. Otherwise, the tool keeps the results of the step. It runs the first candidate with no result alone. If each candidate has a result, it runs the last one alone.
4. If the candidate stops the target again, the tool leaves it out and counts its cause. If it ends well, the tool keeps its result.
5. The next step starts after this candidate.

So one bad call loses the work of at most one step, plus one start of the target.
A target that loses its last lines at a stop (a full output buffer) gives the same snippets.
The single runs find each candidate that stops it, but they need more starts.
Such a target can make the rule skip the wrong probe.

A skipped probe can change the candidates and their numbers.
So if a probe goes to the skip list after the tool kept or left out a candidate, the tool drops all results.
It writes a message that names the probe to standard error.
Then it counts the candidates again and starts again from candidate 0.
Thus all results come from one skip list.
A slow probe on a busy machine can cause this. A longer `--timeout` prevents it.

The output of the target goes to files, so a child process that keeps the output open does not block the tool.
After each start, the tool kills each process of the session of the target.
A child that starts its own session stays alive.

The tool needs a deterministic target: each start must make the same probes and the same candidates.

These cases are errors, and the tool stops with a message and the exit status 1:

- The target gives no line before its first stop.
- The target stops outside a probe while it counts the candidates. A time-out is not an error here.
- A start of one candidate alone prints the pool line, and then stops before the candidate. A time-out is not an error here.
- A start prints a candidate outside its range (or past the number of candidates).
- A count gives fewer candidates than an earlier start with the same skip list showed. Only a target that is not deterministic does this.
- 20 starts in a row make no progress. The next list gives the progress.
- More than 1,000 probes stop the target.

A start makes progress if it does one of these:

- It shows a candidate past all earlier candidates.
- It gives the number of candidates when the tool does not know it. This occurs at the first start, and at the first count after each skipped probe.
- It adds a probe to the skip list.
- It tests one candidate alone, or it leaves that candidate out.

A first time-out at a probe gives no progress.
A time-out that only starts the target again gives no progress.
So a target that always hangs stops with an error after 21 such starts in a row.
The number of candidates limits the single runs of one pass over the candidates.
The limit of 1,000 skipped probes limits the passes, so a broken target cannot loop with no end.

## The Cut Rule

Each kept snippet with a new text counts once.
If more than `--limit` snippets (default 6,000) remain, the tool cuts them by a fixed rule:

- The snippets form groups by their key: the receiver expression and the member.
- Each group keeps at most *K* snippets, at the places floor(*i* × size / *K*) of the group.
- *K* is the largest value that gives `--limit` snippets or fewer in all.
- If the groups are more than `--limit`, *K* is 1, and the first `--limit` snippets stay.

The snippets keep the order of the candidates.
The rule uses no time, no random numbers, and no order of a hash table.
So the same target and the same script give the same files with the same names.
A time-out depends on the speed of the machine, so a slow machine can leave out a slow candidate.

## The Summary

`summary.json` has these values.
The tool also prints them as `NAME=VALUE` lines.

| Value | Meaning |
|---|---|
| `language` | `javascript` or `ruby` |
| `candidates` | The number of candidates |
| `snippets` | The number of snippet files |
| `left_out` | The candidates that are not snippets, for each cause. The causes are `error` (the call gave an error), `crash`, `abort`, `timeout`, `exit`, `duplicate` (the text of an earlier snippet), and `cut` |
| `probes_left_out` | The probes that stopped the target, by cause |
| `cut` | The limit, *K* (`per_group`, or `null` with no cut), and the number of groups |
| `pool` | The argument pool |
| `target_starts` | The number of starts of the target |
| `seconds` | The time of the run |

## Limits

- Reflection finds only builtin functions and their receivers. It finds no syntax forms, such as classes, generators, or `async` functions. So the snippets add nothing to the code of the parser and the interpreter loop.
- A target without reflection (for example without `Object.getOwnPropertyNames`, or without `instance_methods`) gives few snippets.
- The arguments come from the small pool. A call that needs a special argument, such as a valid date string, often gives an error and is left out.
- A snippet ran with no error after the earlier candidates of its step. It can depend on a change of an earlier candidate, but such cases are rare.
