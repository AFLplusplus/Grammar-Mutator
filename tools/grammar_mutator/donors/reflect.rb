#
# american fuzzy lop++ - grammar mutator
# --------------------------------------
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at:
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# The reflection script for Ruby (see doc/donor-snippets.md).
# It lists the builtin calls of the engine by reflection, and it tests each
# call. A snippet is one expression. The receiver is a part of the call,
# with no variable and no begin/rescue, for example
# `Hash.new([1, 2, 3]).value?(-1)`.
# It uses Object.constants, singleton_methods, instance_methods(false),
# instance_method(m).arity, method(m).arity, ancestors, and eval.
#
# The driver puts these lines before the script:
#   REFLECT_FROM = <n>        the first candidate to test
#   REFLECT_TO = <n>          the script stops before this candidate
#   REFLECT_SKIP = [...]      the probes not to do
#   REFLECT_MODE = '...'      the candidates: "calls" (the calls of the
#                             builtins), "check" (only the calls of
#                             REFLECT_PICK), or "texts" (the calls with the
#                             texts). Ruby has no mode "ops": its operators
#                             are methods, so the calls have them.
#   REFLECT_TEXTS = [...]     the texts of mode texts
#   REFLECT_PICK = [...]      the numbers of the calls of mode check, in
#                             order. They get the new numbers 0, 1, ...
# The script prints the lines of reflect.js: @@PROBE, @@POOL, @@TRY,
# @@KEEP, @@TEXT, @@THROW, @@SAME, @@CANDIDATES, and @@DONE.

FROM = Object.const_defined?(:REFLECT_FROM) ? REFLECT_FROM : 0
TO = Object.const_defined?(:REFLECT_TO) ? REFLECT_TO : nil
SKIP = Object.const_defined?(:REFLECT_SKIP) ? REFLECT_SKIP : []
MODE = Object.const_defined?(:REFLECT_MODE) ? REFLECT_MODE : "calls"
TEXTS = Object.const_defined?(:REFLECT_TEXTS) ? REFLECT_TEXTS : []
PICK = {}
(Object.const_defined?(:REFLECT_PICK) ? REFLECT_PICK : []).each { |i| PICK[i] = true }
# The place of text k in the code of a candidate of mode texts: \x01k\x01
PH = 1.chr
# Mode texts uses the texts only for the candidates, not for the probes
$texts_on = false

# Each line goes out at once, if the engine has buffered output
$stdout.sync = true if $stdout.respond_to?(:sync=)

# The fixed argument pool: the code of each value. Reflection adds more
# values below (a large integer, an enumerator, other Enumerable objects).
POOL = ["0", "1", "-1", "8", "3.5", "\"abc\"", ":abc", "[1, 2, 3]", "{a: 1}",
        "(1..3)", "nil", "true", "false", "proc { |x| x }"]
BLOCK = "{ |x| x }"
# The test runs a call with a block with this block in its place. After
# 10,000 calls, the block raises an error. So an endless iterator stops,
# and the candidate counts as an error.
TEST_BLOCK = "{ |x| $__calls += 1; raise \"block limit\" if $__calls > 10000; x }"
MAX_RECEIVERS = 3
MODULE_HOSTS = 2

# The names of the language that stop the program, block it, or reach
# outside it (the processes, the file system, and the network). The script
# does not call a method with such a name, and it does not use these
# constants.
DENY_METHODS = [:exit, :exit!, :abort, :sleep, :kill, :daemon, :fork, :_fork,
                :spawn, :exec, :system, :`, :syscall, :trap, :select, :gets,
                :readline, :readlines, :open, :sysopen, :popen, :pipe,
                :read, :write, :binread, :binwrite, :foreach, :require,
                :require_relative, :load, :autoload, :delete, :unlink,
                :rename, :mkdir, :rmdir, :chdir, :chroot, :chmod, :chown,
                :lchmod, :lchown, :symlink, :link, :truncate, :umask, :utime,
                :mkfifo, :flock, :getaddrinfo]
DENY_CONSTANTS = [:Addrinfo, :Dir]
# The keywords of the language. A method with such a name is not called,
# because the grammar of the mutator cannot parse `r.class` or `r.end`.
KEYWORDS = %w[BEGIN END alias and begin break case class def defined? do else
              elsif end ensure false for if in module next nil not or redo
              rescue retry return self super then true undef unless until
              when while yield __FILE__ __LINE__ __ENCODING__ __method__]
# The operator methods, and the expression that calls each one
BINARY_OPERATORS = %w[+ - * / % ** == != < > <= >= <=> === =~ !~ & | ^ << >>]
UNARY_OPERATORS = { "+@" => "+", "-@" => "-", "~" => "~", "!" => "!" }

# The script raises this error at REFLECT_TO
class ReflectStop < Exception
end

def jstr(s)
  "\"" + s.gsub("\\") { "\\\\" }.gsub("\"") { "\\\"" }.gsub("\n") { "\\n" } + "\""
end

# Print the probe line. Return false for a probe of the skip list: an
# earlier start of the engine stopped in it.
def probe(label)
  return false if SKIP.include?(label)
  puts "@@PROBE " + jstr(label)
  true
end

def try_eval(code)
  return [false, nil] unless probe(code)
  begin
    [true, eval(code)]
  rescue Exception
    [false, nil]
  end
end

# The argument lists for a method of arity a, each an array of codes: []
# once, then one list for each pool entry k with n arguments pool[k],
# pool[k+1], ... An unknown arity (-1, all C methods of mruby) gives lists
# of 1 and of 2 arguments. In mode texts, a method gets one list for each
# text: the text alone.
def arg_lists(a)
  return (0...TEXTS.size).map { |k| [PH + k.to_s + PH] } if MODE == "texts" && $texts_on
  counts = if a < 0
             n = -a - 1
             n < 1 ? [1, 2] : [[n, 4].min]
           else
             [[[a, 1].max, 4].min]
           end
  lists = [[]]
  counts.each do |n|
    POOL.size.times do |k|
      lists << (0...n).map { |i| POOL[(k + i) % POOL.size] }
    end
  end
  lists
end

LOWER = "abcdefghijklmnopqrstuvwxyz_"
UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
WORD = LOWER + UPPER + "0123456789"
def name_ok?(s, first)
  return false if s.size == 0 || !first.include?(s[0])
  body = s[-1] == "?" || s[-1] == "!" ? s[1, s.size - 2] : s[1, s.size - 1]
  body.each_char { |ch| return false unless WORD.include?(ch) }
  true
end

def ident?(s)
  name_ok?(s, LOWER) && !KEYWORDS.include?(s)
end

# The receiver code as the start of a call: a negative number or a hash
# literal gets parentheses
def recv_expr(code)
  code[0] == "-" || code[0] == "{" ? "(#{code})" : code
end

# The code of a call of method m on the expression obj with the argument
# codes args, or nil if the grammar of the mutator cannot parse the form. An
# operator method becomes an operator expression, and a setter becomes an
# assignment.
def call_code(obj, m, args, block)
  s = m.to_s
  list = args.join(", ")
  if ident?(s)
    call = args.empty? ? "#{obj}.#{s}" : "#{obj}.#{s}(#{list})"
    block ? "#{call} #{BLOCK}" : call
  elsif block
    nil
  elsif s == "[]"
    "#{obj}[#{list}]"
  elsif s == "[]="
    args.size == 2 ? "#{obj}[#{args[0]}] = #{args[1]}" : nil
  elsif BINARY_OPERATORS.include?(s)
    args.size == 1 ? "#{obj} #{s} (#{args[0]})" : nil
  elsif UNARY_OPERATORS.key?(s)
    args.empty? ? "#{UNARY_OPERATORS[s]}(#{obj})" : nil
  elsif s[-1] == "=" && ident?(s[0, s.size - 1])
    args.size == 1 ? "#{obj}.#{s[0, s.size - 1]} = (#{args[0]})" : nil
  elsif name_ok?(s, UPPER)
    args.empty? ? "#{obj}.send(#{m.inspect})" : "#{obj}.send(#{m.inspect}, #{list})"
  end
end

$count = 0
$picked = 0

def exact_class?(val, mod)
  val.class == mod
rescue Exception
  mod === val
end

def signature(val)
  "#{val.class}|#{val.inspect}"
rescue Exception
  "?"
end

# The code that the test runs. A call with a block gets the test block in
# place of its block, at the end of the code. The receiver can hold the same
# text (proc { |x| x }), so only the end changes.
def test_code(code, block)
  block ? code[0, code.size - BLOCK.size] + TEST_BLOCK : code
end

# A Ruby string literal in single quotes (no interpolation)
def text_literal(t)
  "'" + t.gsub("\\") { "\\\\" }.gsub("'") { "\\'" } + "'"
end

def result_sig(x)
  "#{x.class}|#{x.inspect}"
rescue Exception
  "?"
end

# Mode texts: the call with the text must run with no error, and the same
# call with "abc" must fail or give another result. The "abc" call runs
# twice: two different results drop the candidate.
def add_text(idx, code, key)
  i = code.index(PH)
  j = code.index(PH, i + 1)
  k = code[i + 1, j - i - 1].to_i
  real = code[0, i] + text_literal(TEXTS[k]) + code[j + 1, code.size]
  plain = code[0, i] + "\"abc\"" + code[j + 1, code.size]
  puts "@@TRY #{idx} " + jstr(real) + " " + jstr(key)
  r = nil
  begin
    r = eval(real)
  rescue Exception
    puts "@@THROW #{idx}"
    return
  end
  keep = true
  begin
    a1 = eval(plain)
    a2 = eval(plain)
    s1 = result_sig(a1)
    keep = s1 == result_sig(a2) && s1 != result_sig(r)
  rescue Exception
    keep = true
  end
  puts(keep ? "@@KEEP #{idx}" : "@@SAME #{idx}")
end

def add(code, key, block = false)
  return if code.nil?
  # Mode texts has no call with a block
  return if MODE == "texts" && block
  idx = $count
  $count += 1
  if MODE == "check"
    return unless PICK.key?(idx)
    idx = $picked
    $picked += 1
  end
  return if idx < FROM
  raise ReflectStop if TO && idx >= TO
  if MODE == "texts"
    add_text(idx, code, key)
    return
  end
  puts "@@TRY #{idx} " + jstr(code) + " " + jstr(key)
  ok = true
  r = nil
  $__calls = 0
  begin
    r = eval(test_code(code, block))
  rescue Exception
    ok = false
  end
  puts(ok ? "@@KEEP #{idx}" : "@@THROW #{idx}")
  if ok && r.is_a?(String) && r.size > 0 && r.size <= 100
    begin
      puts "@@TEXT #{idx} " + jstr(r)
    rescue Exception
    end
  end
end

def add_calls(obj, m, arity)
  return if DENY_METHODS.include?(m)
  key = "#{obj} | #{m}"
  arg_lists(arity).each { |args| add(call_code(obj, m, args, false), key) }
  add(call_code(obj, m, [], true), key, true)
end

def arity_of(mod, m, kind)
  label = "arity #{mod}#{kind == :instance ? "#" : "."}#{m}"
  return -1 unless probe(label)
  um = kind == :instance ? mod.instance_method(m) : mod.method(m)
  um.arity
rescue Exception
  -1
end

# The modules and classes of the constants, in name order
world = []
Object.constants.sort.each do |c|
  next if DENY_CONSTANTS.include?(c) || c.to_s.start_with?("REFLECT_")
  v = Object.const_get(c) rescue next
  next unless v.is_a?(Module)
  next unless name_ok?(c.to_s, UPPER) && WORD.include?(c.to_s[-1])
  next if v == ReflectStop
  next if v.is_a?(Class) && v.ancestors.any? { |a| a.to_s == "IO" }
  world << [c.to_s, v]
end

# The receivers of each class: [code, value], each signature once
receivers = {}
world.each do |name, mod|
  next unless mod.is_a?(Class)
  list = receivers[name] = []
  sigs = []
  try_receiver = lambda do |code|
    return if list.size >= MAX_RECEIVERS
    ok, val = try_eval(code)
    return unless ok && exact_class?(val, mod)
    sg = signature(val)
    return if sigs.include?(sg) || list.any? { |c, _| c == code }
    sigs << sg
    list << [code, val]
  end
  POOL.each { |lit| try_receiver.call(lit) }
  ["8", "[1, 2, 3]", "\"abc\"", ""].each { |a| try_receiver.call(a == "" ? "#{name}.new" : "#{name}.new(#{a})") }
  arg_lists(arity_of(mod, :initialize, :instance)).each do |a|
    try_receiver.call(a.empty? ? "#{name}.new" : "#{name}.new(#{a.join(", ")})")
  end
  # The class methods can make receivers too
  (mod.singleton_methods rescue []).sort.each do |m|
    next if DENY_METHODS.include?(m) || !ident?(m.to_s)
    try_receiver.call("#{name}.#{m}([1, 2, 3])")
    try_receiver.call("#{name}.#{m}(1, 2, 3)")
  end
end

# Grow the pool from the receivers that reflection found.
extra = []
pool_classes = POOL.map { |c| (eval(c).class rescue nil) }
# 1. A large integer (more than 64 bits), if the engine has it
big = "18446744073709551617"
ok, val = try_eval(big)
extra << big if ok && val.is_a?(Integer)
# 2. An enumerator: a method of the array literal, with no argument and no
# block, whose result is of a new class that has `next`
arr = POOL.find { |c| (eval(c).class == Array rescue false) }
if arr
  (eval(arr).class.instance_methods(false) rescue []).sort.each do |m|
    next if DENY_METHODS.include?(m) || !ident?(m.to_s) || m.to_s[-1] == "!"
    code = "#{arr}.#{m}"
    ok, val = try_eval(code)
    next unless ok
    c = (val.class rescue nil)
    next if c.nil? || pool_classes.include?(c)
    if (c.instance_methods.include?(:next) rescue false)
      extra << code
      break
    end
  end
end
# 3. The first receiver of each class that includes a module of the array
# literal (Enumerable) and is no class of the pool
if arr
  mods = eval(arr).class.ancestors.select { |a| !a.is_a?(Class) && a.to_s != "Kernel" }
  world.each do |name, mod|
    next unless mod.is_a?(Class) && receivers[name] && receivers[name].size > 0
    next if pool_classes.include?(mod)
    next unless mods.any? { |md| mod.ancestors.include?(md) }
    next if extra.any? { |e| (eval(e).class == mod rescue false) }
    extra << receivers[name][0][0]
  end
end
extra.each { |e| POOL << e }
puts "@@POOL [" + POOL.map { |c| jstr(c) }.join(", ") + "]"

$texts_on = true
begin
  world.each do |name, mod|
    (mod.singleton_methods rescue []).sort.each do |m|
      add_calls(name, m, arity_of(mod, m, :singleton))
    end
    own = (mod.instance_methods(false) rescue []).sort
    if mod.is_a?(Class)
      hosts = [[name, mod]]
    else
      # A module gets the receivers of the classes that include it
      hosts = world.select { |n, k| k.is_a?(Class) && k != mod && k.ancestors.include?(mod) && receivers[n] && receivers[n].size > 0 }
      hosts = hosts.sort_by { |n, k| [k.ancestors.size, n] }.first(MODULE_HOSTS)
    end
    hosts.each do |hname, hmod|
      recv = mod.is_a?(Class) ? receivers[hname] : receivers[hname].first(1)
      # Mode texts uses only the first receiver of a class
      recv = recv.first(1) if MODE == "texts"
      recv.each do |rc, _|
        obj = recv_expr(rc)
        own.each { |m| add_calls(obj, m, arity_of(mod, m, :instance)) }
        next unless mod.is_a?(Class)
        # The methods of the ancestor classes that have no receiver
        hmod.ancestors[1, hmod.ancestors.size].each do |anc|
          next unless anc.is_a?(Class)
          next if receivers[anc.to_s] && receivers[anc.to_s].size > 0
          next if anc == Object || anc == BasicObject
          (anc.instance_methods(false) rescue []).sort.each do |m|
            add_calls(obj, m, arity_of(anc, m, :instance))
          end
        end
      end
    end
  end
  puts "@@CANDIDATES #{MODE == "check" ? $picked : $count}"
rescue ReflectStop
end
puts "@@DONE"
