# Validity check 2026-12-02

## What it measured

The first result of the validity check, on the Linux host with an AMD Ryzen
5 3600X. The mutator is commit `3fe4486` of the branch that added the check
(see `versions.txt`). Its mutator code is the same as on `stable` after the
default trim limit (#93). The settings are in the table below: 50 seeds for
each target, 25 outputs of each stage for each seed, 25 trim steps for each
seed, random seed 1, and a limit of 1 s.

## Commands

```bash
campaign/run-campaign.sh --validity --out doc/validity/2026-12-02
```

The first run of this folder used no `--out`. Later runs made the folder
again after fixes of the tools. The fix of the result classes changed one
Ruby line, and the other fixes changed no line of the results files. The
last run started at 08:54:10 UTC and stopped at 08:55:04 UTC, after the
image build.

## Notes

- A second run of the same command (with `--out` outside the working tree)
  gave the same four fields on each line of both results files, also the
  same timeouts.
- One of the 50 JavaScript seeds gives no tree
  (`test262_built-ins_Number_prototype_toString_numeric-literal-tostring-radix-2.js`),
  so the JavaScript part has 49 trees.
- JavaScript against the validity spike after #91 (the throwaway check that
  came before this tool: another sample of 50 seeds, release 1.3.0 with
  #91, on an Apple M4). The spike files are not in the repository. The
  numbers below come from its summary. The shares of OK, SyntaxError,
  ReferenceError, TypeError, and Timeout:

  | Stage | Spike after #91 | This result |
  |---|---|---|
  | rules | 13.8 / 72.5 / 8.6 / 3.2 / 0.2 | 14.1 / 76.5 / 6.9 / 2.1 / 0.0 |
  | random | 38.3 / 41.4 / 13.9 / 3.8 / 0.1 | 38.6 / 41.7 / 13.2 / 5.7 / 0.1 |
  | recursive | 53.0 / 8.5 / 0.5 / 30.1 / 2.5 | 59.1 / 8.6 / 0.1 / 30.6 / 0.7 |
  | splice | 52.2 / 3.5 / 33.8 / 6.1 / 0.7 | 62.4 / 4.1 / 25.2 / 6.6 / 0.2 |
  | trim | 60.2 / 0.6 / 34.1 / 3.4 / 0.0 | 60.6 / 0.6 / 33.8 / 4.6 / 0.1 |
  | all | 43.5 / 25.3 / 18.2 / 9.3 / 0.7 | 46.8 / 26.5 / 15.7 / 10.0 / 0.2 |

  The two samples are different, so the comparison is about the size of
  each class. The order of the stages and of the classes is the same. The
  largest differences are in the splice stage (OK 62.4% against 52.2%,
  ReferenceError 25.2% against 33.8%) and in the timeouts of the recursive
  stage (0.7% against 2.5%). Splice takes subtrees from the other seeds of
  the sample, so its names depend on the sample.
- The rules stage still gives the most SyntaxErrors (76.5%). The largest
  SyntaxError messages over all stages: "Unexpected end of input" (194),
  "Super is not allowed to be used here" (155), "Invalid left-hand side
  expression in prefix operation" (141), "Identifier expected" (140), and
  "Invalid left-hand side in assignment" (131). JerryScript cuts each message at 63
  characters, so some messages in the tables end early.
- "Expected ';' token" comes 99 times: 59 in rules, 15 in random, 19 in
  recursive, 4 in splice, and 2 in trim. After #91, the spike had 93, with
  none in trim.
- Timeouts: 14 of the 6,069 JavaScript outputs (0.2%): 9 in recursive, 3 in
  splice, 1 in random, and 1 in trim. No Ruby output timed out. The rate is
  near that of the smoke campaign: in `js-custom` of
  [2026-12-02](../../campaigns/2026-12-02/README.md), 555 of 338,985 runs
  (0.16%) timed out. A timeout costs the full 1 s, and an average run there
  takes about 11 ms, so these few runs take about 15% of the run time.
- No output gave a signal in either target.
- Ruby: the first result. Only 3 of the 50 seeds (6.0%) run with no error.
  The Ruby seeds come from the grammar generator, not from real programs.
  So they call methods that do not exist (NoMethodError), use `break` or
  `next` outside a loop (LocalJumpError), use `yield` outside a method
  ("invalid yield"), or repeat an argument name ("duplicated argument
  name"). The outputs follow the seeds: 10.4% OK in all stages, and 21.2% in
  the trim stage, where a trim can remove the code that fails. For Ruby,
  this check shows mostly the seeds.
- The results files hold one line for each output, about 1 MB together.

<!-- validity.py: start of the generated part -->

## Settings

| Setting | Value |
|---|---|
| Seeds for each target | 50 |
| Random seed | 1 |
| Outputs for each stage and seed | 25 |
| Trim steps for each seed | 25 |
| Time limit (ms) | 1000 |

## JavaScript (JerryScript)

Seeds: 50, with a tree: 49. Outputs: 6,069 (empty outputs not written: 56).

| Stage | Outputs | OK | SyntaxError | ReferenceError | TypeError | Other error | Timeout | Signal |
|---|---|---|---|---|---|---|---|---|
| seed | 49 | 100.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| rules | 1,225 | 14.1% | 76.5% | 6.9% | 2.1% | 0.3% | 0.0% | 0.0% |
| random | 1,222 | 38.6% | 41.7% | 13.2% | 5.7% | 0.7% | 0.1% | 0.0% |
| recursive | 1,225 | 59.1% | 8.6% | 0.1% | 30.6% | 0.9% | 0.7% | 0.0% |
| splice | 1,225 | 62.4% | 4.1% | 25.2% | 6.6% | 1.5% | 0.2% | 0.0% |
| trim | 1,172 | 60.6% | 0.6% | 33.8% | 4.6% | 0.3% | 0.1% | 0.0% |
| all | 6,069 | 46.8% | 26.5% | 15.7% | 10.0% | 0.7% | 0.2% | 0.0% |

No output gave a signal.

### Common messages: SyntaxError

| Count | Message |
|---|---|
| 194 | SyntaxError: Unexpected end of input |
| 155 | SyntaxError: Super is not allowed to be used here |
| 141 | SyntaxError: Invalid left-hand side expression in prefix operat |
| 140 | SyntaxError: Identifier expected |
| 131 | SyntaxError: Invalid left-hand side in assignment |
| 128 | SyntaxError: Expected new.target expression |
| 99 | SyntaxError: Expected ')' token |
| 99 | SyntaxError: Expected ';' token |
| 80 | SyntaxError: Invalid left-hand side expression in postfix opera |
| 31 | SyntaxError: Invalid JSON format |

### Common messages: ReferenceError

| Count | Message |
|---|---|
| 35 | ReferenceError: x is not defined |
| 33 | ReferenceError: a is not defined |
| 31 | ReferenceError: as is not defined |
| 30 | ReferenceError: of is not defined |
| 29 | ReferenceError: let is not defined |
| 27 | ReferenceError: async is not defined |
| 26 | ReferenceError: yield is not defined |
| 25 | ReferenceError: from is not defined |
| 21 | ReferenceError: obj is not defined |
| 20 | ReferenceError: result is not defined |

### Common messages: TypeError

| Count | Message |
|---|---|
| 373 | TypeError: Expected a function |
| 26 | TypeError: Cannot read property 'sameValue' of undefined |
| 17 | TypeError: Cannot read property 'exec' of undefined |
| 16 | TypeError: Cannot read property 'length' of undefined |
| 12 | TypeError: Cannot read property 'throws' of undefined |
| 11 | TypeError: Expected an object |
| 8 | TypeError: Argument cannot be converted to an object |
| 6 | TypeError: Argument is not an object |
| 6 | TypeError: Cannot convert a BigInt value to a number |
| 6 | TypeError: Cannot read property 'compareArray' of undefined |

## Ruby (mruby)

Seeds: 50, with a tree: 50. Outputs: 5,720 (empty outputs not written: 0).

| Stage | Outputs | OK | SyntaxError | NoMethodError | LocalJumpError | TypeError | NameError | Other error | Timeout | Signal |
|---|---|---|---|---|---|---|---|---|---|---|
| seed | 50 | 6.0% | 28.0% | 26.0% | 30.0% | 8.0% | 2.0% | 0.0% | 0.0% | 0.0% |
| rules | 1,138 | 8.6% | 30.7% | 29.0% | 22.0% | 6.8% | 1.5% | 1.5% | 0.0% | 0.0% |
| random | 1,250 | 14.6% | 29.1% | 23.4% | 21.9% | 7.7% | 2.5% | 0.8% | 0.0% | 0.0% |
| recursive | 1,225 | 4.1% | 31.7% | 25.1% | 28.9% | 8.2% | 2.0% | 0.1% | 0.0% | 0.0% |
| splice | 1,250 | 6.4% | 30.3% | 25.6% | 25.7% | 8.6% | 2.5% | 0.9% | 0.0% | 0.0% |
| trim | 857 | 21.2% | 27.5% | 21.2% | 20.5% | 6.1% | 3.2% | 0.2% | 0.0% | 0.0% |
| all | 5,720 | 10.4% | 30.0% | 25.0% | 24.0% | 7.6% | 2.3% | 0.7% | 0.0% | 0.0% |

No output gave a signal.

### Common messages: SyntaxError

| Count | Message |
|---|---|
| 1,128 | invalid yield (SyntaxError) |
| 508 | duplicated argument name |
| 39 | syntax error, unexpected end of file, expecting '\|' |
| 25 | syntax error, unexpected end of file, expecting ')' |
| 4 | syntax error, unexpected '.' |
| 2 | syntax error, unexpected "'in'" |
| 2 | syntax error, unexpected "'when'" |
| 2 | syntax error, unexpected end of file |
| 1 | syntax error, unexpected "'END'" |
| 1 | syntax error, unexpected "'and'" |

### Common messages: NoMethodError

| Count | Message |
|---|---|
| 362 | undefined method 'continue' for Object (NoMethodError) |
| 98 | undefined method 'tMATCH' for Object (NoMethodError) |
| 96 | undefined method 'assoc\_list' for Integer (NoMethodError) |
| 94 | undefined method 'utc' for Object (NoMethodError) |
| 89 | undefined method 'stop\_exc' for Object (NoMethodError) |
| 83 | undefined method 'line' for Object (NoMethodError) |
| 78 | undefined method 'cos' for String (NoMethodError) |
| 69 | undefined method 'keyword\_yield' for Integer (NoMethodError) |
| 68 | undefined method 'block\_arg' for Integer (NoMethodError) |
| 67 | undefined method 'ps' for String (NoMethodError) |

### Common messages: LocalJumpError

| Count | Message |
|---|---|
| 821 | unexpected break (LocalJumpError) |
| 554 | unexpected next (LocalJumpError) |

<!-- validity.py: end of the generated part -->
