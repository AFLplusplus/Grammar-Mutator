Building Fuzzing Targets
===

This page shows how to build two fuzzing targets with the AFL++ compilers:

- `json-parser`
- `mruby`

## `json-parser`

```bash
git clone https://github.com/h1994st/json-parser.git
cd json-parser
CC=afl-clang CXX=afl-clang++ ./configure
make
afl-clang examples/test_json.c -I. libjsonparser.a -lm -o test_json
# Target: `test_json`
```

## `mruby`

mruby 4.0.0 builds with the AFL++ compilers and its default build
configuration. The `mruby` command reads the test case file, so it needs no
harness. The build needs Ruby, `rake`, `bison`, and `gperf`.

```bash
sudo apt install ruby rake bison gperf
wget -O mruby-4.0.0.tar.gz https://github.com/mruby/mruby/archive/refs/tags/4.0.0.tar.gz
echo "e2ea271dbed14e9f2b33df773ae447b747dbc242ce2675022c0a57efea85a7b4  mruby-4.0.0.tar.gz" | sha256sum -c -
tar -xzf mruby-4.0.0.tar.gz
cd mruby-4.0.0
CC=afl-clang-fast CXX=afl-clang-fast++ LD=afl-clang-fast rake -m -j"$(nproc)"
# Target: ./bin/mruby @@
```

The campaign image (`campaign/Dockerfile`) uses the same commands.
[ruby-seeds.md](ruby-seeds.md) makes seeds from the tests and benchmarks of
mruby 4.0.0.

## JavaScript Seeds

This page does not build a JavaScript engine. For the JavaScript grammar,
[javascript-seeds.md](javascript-seeds.md) makes seeds from the test suites
of JavaScript engines. It also gives the JerryScript v3.0.0 build that its
filter uses.
