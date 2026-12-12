//
// american fuzzy lop++ - grammar mutator
// --------------------------------------
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at:
//
//   http://www.apache.org/licenses/LICENSE-2.0
//
// The reflection script for JavaScript (see doc/donor-snippets.md).
// It lists the builtin calls of the engine by reflection, and it tests each
// call. A snippet is one expression statement. The receiver is a part of the
// call, with no variable, for example `new Int16Array(8).join();`.
// The script uses ES5 syntax only. A candidate with newer syntax is a text
// for eval, so an older engine gives an error for it. The script holds no
// name of a builtin function.
//
// The driver puts these lines before the script:
//   var REFLECT_FROM = <n>;     the first candidate to test
//   var REFLECT_TO = <n>;       the script stops before this candidate
//   var REFLECT_SKIP = [...];   the probes not to do
//   var REFLECT_MODE = "...";   the candidates: "calls" (the calls of the
//                               builtins), "ops" (the operators of the
//                               language with the values of the pool),
//                               "check" (only the calls of REFLECT_PICK), or
//                               "texts" (the calls with the texts)
//   var REFLECT_TEXTS = [...];  the texts of mode texts
//   var REFLECT_PICK = [...];   the numbers of the calls of mode check, in
//                               order. They get the new numbers 0, 1, ...
// The script prints these lines:
//   @@PROBE <json>             a probe starts (a receiver code or a label)
//   @@POOL <json>              the argument pool
//   @@TRY <i> <json> <json>    candidate i starts (its code and its group key)
//   @@KEEP <i>                 candidate i ran with no error
//   @@TEXT <i> <json>          the result of candidate i is a text (modes
//                               calls and check, 1 to 100 characters)
//   @@THROW <i>                candidate i threw an error
//   @@SAME <i>                 candidate i ran, but its text does not change
//                               the result (mode texts)
//   @@CANDIDATES <n>           the number of candidates (after the last one)
//   @@DONE                     the end of the script
(function (G) {
  var out = (typeof print === "function") ? print :
    function (s) { console.log(s); };
  var gopn = Object.getOwnPropertyNames;
  var gpo = Object.getPrototypeOf;
  var gopd = Object.getOwnPropertyDescriptor;
  var gops = (typeof Object.getOwnPropertySymbols === "function") ?
    Object.getOwnPropertySymbols : null;
  var stringify = JSON.stringify;
  var indirectEval = eval;
  var from = (typeof G.REFLECT_FROM === "number") ? G.REFLECT_FROM : 0;
  var to = (typeof G.REFLECT_TO === "number") ? G.REFLECT_TO : Infinity;
  var skip = (G.REFLECT_SKIP instanceof Array) ? G.REFLECT_SKIP : [];
  var MODE = (typeof G.REFLECT_MODE === "string") ? G.REFLECT_MODE : "calls";
  var TEXTS = (G.REFLECT_TEXTS instanceof Array) ? G.REFLECT_TEXTS : [];
  var PICK = {};
  if (G.REFLECT_PICK instanceof Array) {
    for (var p0 = 0; p0 < G.REFLECT_PICK.length; p0++) PICK[G.REFLECT_PICK[p0]] = 1;
  }
  // The place of text k in the code of a candidate of mode texts: \u0001k\u0001
  var PH = "\u0001";
  var PH_RE = /\u0001([0-9]+)\u0001/g;
  // Mode texts uses the texts only for the candidates, not for the probes
  var textsOn = false;
  // The script throws this value at REFLECT_TO
  var STOP = {};

  // The fixed argument pool: the code of each value. Reflection adds more
  // values below (a BigInt, a typed array, a Proxy, an iterator).
  var POOL = ["0", "1", "-1", "8", "3.5", "\"abc\"", "[1, 2, 3]", "{a: 1}",
    "function (x) { return x; }", "null", "undefined"];
  var IDENT = /^[A-Za-z_$][A-Za-z0-9_$]*$/;
  var SKIP_KEYS = { "constructor": 1, "prototype": 1, "arguments": 1, "caller": 1 };
  var MAX_RECEIVERS = 3;

  // Print the probe line. Return false for a probe of the skip list: an
  // earlier start of the engine stopped in it.
  function probe(label) {
    for (var q = 0; q < skip.length; q++) if (skip[q] === label) return false;
    out("@@PROBE " + stringify(label));
    return true;
  }

  function tryEval(code) {
    if (!probe(code)) return { ok: false };
    try { return { ok: true, value: indirectEval("(" + code + ")") }; }
    catch (e) { return { ok: false }; }
  }

  // The argument lists for a function of length n: () once, then one list
  // for each pool entry k with max(n, 1) arguments pool[k], pool[k+1], ...
  // A function of length 0 can take any count, so it also gets 2 arguments.
  // In mode texts, a candidate gets one list for each text: the text alone.
  function argLists(n) {
    var lists = [""], k, i, a, counts, c;
    if (MODE === "texts" && textsOn) {
      lists = [];
      for (k = 0; k < TEXTS.length; k++) lists.push(PH + k + PH);
      return lists;
    }
    if (n > 4) n = 4;
    counts = (n < 1) ? [1, 2] : [n];
    for (c = 0; c < counts.length; c++) {
      for (k = 0; k < POOL.length; k++) {
        a = [];
        for (i = 0; i < counts[c]; i++) a.push(POOL[(k + i) % POOL.length]);
        lists.push(a.join(", "));
      }
    }
    return lists;
  }

  // The code of each symbol that a global object holds, for example the
  // code of a well-known symbol
  var symCode = [];
  function symbolExpr(s) {
    for (var i = 0; i < symCode.length; i++) {
      if (symCode[i][0] === s) return symCode[i][1];
    }
    return null;
  }

  function access(objCode, key) {
    if (typeof key !== "string") return objCode + "[" + symbolExpr(key) + "]";
    if (IDENT.test(key)) return objCode + "." + key;
    return objCode + "[" + stringify(key) + "]";
  }

  // The receiver code as the start of a member expression. A number
  // literal, an object literal, or a function expression gets parentheses.
  var CALLISH = /^[A-Za-z_$][A-Za-z0-9_$.]*\(/;
  function recvExpr(code) {
    if (code.indexOf("new ") === 0 || code.charAt(0) === "[" || code.charAt(0) === "\"" ||
        CALLISH.test(code) || IDENT.test(code)) return code;
    return "(" + code + ")";
  }

  function ownKeys(o) {
    var keys = [], names, i;
    try { names = gopn(o); } catch (e) { return keys; }
    for (i = 0; i < names.length; i++) keys.push(names[i]);
    if (gops) {
      try { names = gops(o); } catch (e2) { names = []; }
      for (i = 0; i < names.length; i++) {
        if (symbolExpr(names[i]) !== null) keys.push(names[i]);
      }
    }
    return keys;
  }

  // The global objects and functions, in name order. The script leaves out
  // its own output function and the values of the driver.
  var globalNames = gopn(G).sort();
  var globals = []; // [name, value]
  var i, j, k, name, v;
  for (i = 0; i < globalNames.length; i++) {
    name = globalNames[i];
    if (!IDENT.test(name) || name.indexOf("REFLECT_") === 0) continue;
    try { v = G[name]; } catch (e) { continue; }
    if (v === G || v === out) continue;
    if (typeof v !== "function" && (typeof v !== "object" || v === null)) continue;
    globals.push([name, v]);
  }
  for (i = 0; i < globals.length; i++) {
    var names2;
    try { names2 = gopn(globals[i][1]); } catch (e) { continue; }
    for (j = 0; j < names2.length; j++) {
      var d0;
      try { d0 = gopd(globals[i][1], names2[j]); } catch (e) { continue; }
      if (d0 && "value" in d0 && typeof d0.value === "symbol" && symbolExpr(d0.value) === null) {
        symCode.push([d0.value, globals[i][0] + "." + names2[j]]);
      }
    }
  }

  function isConstructor(f) {
    var d;
    try { d = gopd(f, "prototype"); } catch (e) { return false; }
    return !!(d && d.value && (typeof d.value === "object" || typeof d.value === "function"));
  }

  function literal(x) {
    var t = typeof x;
    if (t === "string") return stringify(x);
    if (t === "boolean") return String(x);
    if (t === "number" && isFinite(x) && !(x === 0 && 1 / x < 0)) return String(x);
    if (t === "bigint") return String(x) + "n";
    return null;
  }

  // A signature of a value. Two receivers with one signature are the same
  // in effect (for example new Map() and new Map(null)).
  function signature(x) {
    var s, n, l;
    try { s = String(x); } catch (e) { s = "?"; }
    try { n = gopn(Object(x)).length; } catch (e) { n = -1; }
    try { l = x.length + "/" + x.byteLength + "/" + x.size; } catch (e) { l = "?"; }
    return typeof x + "|" + s + "|" + n + "|" + l;
  }

  function isInstance(x, C) {
    if (x === null || x === undefined) return false;
    try { return gpo(Object(x)) === C.prototype; } catch (e) { return false; }
  }

  // The receivers of each constructor: [code, value, signature]
  var receivers = {};
  function addReceiver(n, C, code) {
    var list = receivers[n];
    if (list.length >= MAX_RECEIVERS) return;
    var r = tryEval(code);
    if (!r.ok || !isInstance(r.value, C)) return;
    var lit = literal(r.value);
    if (lit !== null) code = lit;
    var sg = signature(r.value);
    for (var q = 0; q < list.length; q++) if (list[q][0] === code || list[q][2] === sg) return;
    list.push([code, r.value, sg]);
  }
  var ctorArgs = ["8", "[1, 2, 3]", "\"abc\"", ""];
  var ctors = [];
  function findReceivers(name, v) {
    for (j = 0; j < POOL.length; j++) addReceiver(name, v, POOL[j]);
    for (j = 0; j < ctorArgs.length; j++) addReceiver(name, v, "new " + name + "(" + ctorArgs[j] + ")");
    for (j = 0; j < ctorArgs.length; j++) addReceiver(name, v, name + "(" + ctorArgs[j] + ")");
    var cl = argLists(v.length);
    for (j = 0; j < cl.length; j++) addReceiver(name, v, "new " + name + "(" + cl[j] + ")");
    // The static functions of the constructor can make receivers too
    var sk = ownKeys(v);
    for (j = 0; j < sk.length; j++) {
      if (typeof sk[j] !== "string" || SKIP_KEYS.hasOwnProperty(sk[j])) continue;
      var sd;
      try { sd = gopd(v, sk[j]); } catch (e) { continue; }
      if (!sd || typeof sd.value !== "function") continue;
      addReceiver(name, v, access(name, sk[j]) + "([1, 2, 3])");
      addReceiver(name, v, access(name, sk[j]) + "(1, 2, 3)");
    }
  }
  for (i = 0; i < globals.length; i++) {
    name = globals[i][0]; v = globals[i][1];
    if (typeof v !== "function" || !isConstructor(v)) continue;
    ctors.push(globals[i]);
    receivers[name] = [];
    findReceivers(name, v);
  }
  // A constructor with no receiver yet can take the receiver of another one
  for (i = 0; i < ctors.length; i++) {
    name = ctors[i][0]; v = ctors[i][1];
    if (receivers[name].length > 0) continue;
    for (j = 0; j < ctors.length; j++) {
      var rl = receivers[ctors[j][0]];
      if (rl.length > 0) addReceiver(name, v, "new " + name + "(" + rl[0][0] + ")");
    }
  }

  // The prototypes of the constructors with a receiver. The members of
  // another prototype (for example of a constructor that cannot make a
  // receiver) go to the receivers of the constructors below it.
  var globalProtos = [];
  for (i = 0; i < ctors.length; i++) {
    if (receivers[ctors[i][0]].length > 0) globalProtos.push(ctors[i][1].prototype);
  }
  function isGlobalProto(p) {
    for (var q = 0; q < globalProtos.length; q++) if (globalProtos[q] === p) return true;
    return false;
  }

  // Grow the pool from the receivers that reflection found.
  var extra = [];
  // 1. A primitive of a type that the pool does not have (a BigInt, a symbol)
  var poolTypes = {};
  for (i = 0; i < POOL.length; i++) poolTypes[typeof indirectEval("(" + POOL[i] + ")")] = 1;
  for (i = 0; i < ctors.length; i++) {
    var rs = receivers[ctors[i][0]];
    for (j = 0; j < rs.length; j++) {
      var t = typeof rs[j][1];
      if (t !== "object" && t !== "function" && !poolTypes.hasOwnProperty(t)) {
        poolTypes[t] = 1;
        extra.push(rs[j][0]);
      }
    }
  }
  // 2. An indexed object of a hidden class: a receiver with a number at
  // index 0, whose prototype chain has a prototype of no constructor with a
  // receiver (a typed array)
  var indexed = false;
  for (i = 0; i < ctors.length && !indexed; i++) {
    var rs2 = receivers[ctors[i][0]];
    for (j = 0; j < rs2.length && !indexed; j++) {
      var x = rs2[j][1];
      if (typeof x !== "object" || x === null) continue;
      var p0 = gpo(gpo(x));
      if (p0 && p0 !== Object.prototype && !isGlobalProto(p0) && typeof x[0] === "number" && x.length > 0) {
        indexed = true;
        extra.push(rs2[j][0]);
      }
    }
  }
  // 3. A proxy: a global function with no prototype that `new F(target,
  // handler)` accepts, with a handler from a global object whose functions
  // the proxy calls as traps. Each trap calls the function of its name.
  var proxyCode = null;
  for (i = 0; i < globals.length && proxyCode === null; i++) {
    var P = globals[i][1];
    if (typeof P !== "function" || isConstructor(P)) continue;
    for (j = 0; j < globals.length && proxyCode === null; j++) {
      var H = globals[j][1];
      if (typeof H !== "object" || H === null) continue;
      var hk, fn = [], calls = { n: 0 };
      try { hk = gopn(H); } catch (e) { continue; }
      for (k = 0; k < hk.length; k++) {
        try {
          if (IDENT.test(hk[k]) && typeof H[hk[k]] === "function") fn.push(hk[k]);
        } catch (e) {}
      }
      if (fn.length === 0) continue;
      if (!probe("proxy " + globals[i][0] + " " + globals[j][0])) continue;
      var handler = {};
      for (k = 0; k < fn.length; k++) {
        handler[fn[k]] = (function (f, h) {
          return function () { calls.n++; return f.apply(h, arguments); };
        })(H[fn[k]], H);
      }
      try {
        var px = new P(function (y) { return y; }, handler);
        var dummy = px.a; dummy = ("a" in px); gopn(px);
      } catch (e) { continue; }
      if (calls.n >= 3) {
        var parts = [];
        for (k = 0; k < fn.length; k++) {
          parts.push(fn[k] + ": function () { return " + globals[j][0] + "." + fn[k] +
            ".apply(null, arguments); }");
        }
        proxyCode = "new " + globals[i][0] + "(function (x) { return x; }, {" + parts.join(", ") + "})";
        if (tryEval(proxyCode).ok) extra.push(proxyCode); else proxyCode = null;
      }
    }
  }
  // 4. An iterator: a symbol-keyed method of length 0 of a receiver that
  // returns an object with a `next` function. Each new prototype counts.
  var iterators = []; // [code, value]
  var iterProtos = [];
  for (i = 0; i < ctors.length; i++) {
    var rs3 = receivers[ctors[i][0]];
    if (rs3.length === 0) continue;
    var rv = rs3[0][1];
    for (j = 0; j < symCode.length; j++) {
      var f0;
      try { f0 = Object(rv)[symCode[j][0]]; } catch (e) { continue; }
      if (typeof f0 !== "function" || f0.length !== 0) continue;
      var code = recvExpr(rs3[0][0]) + "[" + symCode[j][1] + "]()";
      var it = tryEval(code);
      if (!it.ok || typeof it.value !== "object" || it.value === null || typeof it.value.next !== "function") continue;
      var ip = gpo(it.value), seenP = false;
      for (k = 0; k < iterProtos.length; k++) if (iterProtos[k] === ip) seenP = true;
      if (seenP) continue;
      iterProtos.push(ip);
      iterators.push([code, it.value]);
    }
  }
  if (iterators.length > 0) extra.push(iterators[0][0]);
  for (i = 0; i < extra.length; i++) POOL.push(extra[i]);
  out("@@POOL " + stringify(POOL));

  // The script makes and tests the candidates one by one, because the heap
  // of a small engine cannot hold the list. The order is fixed, so an index
  // names a candidate.
  var count = 0, picked = 0;
  function add(code, key) {
    var idx = count++;
    if (MODE === "check") {
      if (!PICK.hasOwnProperty(idx)) return;
      idx = picked++;
    }
    if (idx < from) return;
    if (idx >= to) throw STOP;
    if (MODE === "texts") { addText(idx, code, key); return; }
    out("@@TRY " + idx + " " + stringify(code) + " " + stringify(key));
    var threw = false, r;
    try { r = indirectEval(code); } catch (e) { threw = true; }
    out((threw ? "@@THROW " : "@@KEEP ") + idx);
    if (!threw && (MODE === "calls" || MODE === "check") && typeof r === "string" &&
        r.length > 0 && r.length <= 100) {
      out("@@TEXT " + idx + " " + stringify(r));
    }
  }

  // A signature of a result, to compare two results
  function resultSig(x) {
    var s;
    try { s = stringify(x); } catch (e) { s = undefined; }
    if (typeof s !== "string") { try { s = String(x); } catch (e2) { s = "?"; } }
    return typeof x + "|" + s;
  }

  // Mode texts: the call with the text must run with no error, and the same
  // call with "abc" must fail or give another result. The "abc" call runs
  // twice: two different results drop the candidate (a result that changes
  // by itself does not count).
  function addText(idx, code, key) {
    var real = code.replace(PH_RE, function (m, k) { return stringify(TEXTS[+k]); });
    var plain = code.replace(PH_RE, function () { return "\"abc\""; });
    out("@@TRY " + idx + " " + stringify(real) + " " + stringify(key));
    var r, a1, a2;
    try { r = indirectEval(real); } catch (e) { out("@@THROW " + idx); return; }
    var keep = true;
    try { a1 = indirectEval(plain); a2 = indirectEval(plain); } catch (e2) { keep = null; }
    if (keep !== null) {
      var s1 = resultSig(a1);
      keep = (s1 === resultSig(a2)) && s1 !== resultSig(r);
    }
    out((keep === false ? "@@SAME " : "@@KEEP ") + idx);
  }

  // The operators of the language. The list is knowledge of the language,
  // not of the builtins of an engine.
  var UNARY = ["-", "+", "!", "~", "typeof ", "void "];
  var BINARY = ["+", "-", "*", "/", "%", "**", "<<", ">>", ">>>", "&", "|", "^",
    "==", "!=", "===", "!==", "<", ">", "<=", ">=", "&&", "||", "??", "in",
    "instanceof", ","];
  var ASSIGN = ["=", "+=", "-=", "*=", "/=", "%=", "**=", "<<=", ">>=", ">>>=",
    "&=", "|=", "^=", "&&=", "||=", "??="];

  // Mode ops: one expression for each operator form and each value of the
  // pool. A binary operator gets the pairs (k, k) and (k, k + 1). An
  // assignment changes the element of an array literal. The group key is
  // the operator.
  function addOps() {
    var n = POOL.length, q, o, w, pairs;
    for (q = 0; q < n; q++) {
      var a = "(" + POOL[q] + ")", b = "(" + POOL[(q + 1) % n] + ")";
      pairs = [[a, a], [a, b]];
      for (o = 0; o < UNARY.length; o++) add(UNARY[o] + a + ";", "unary " + UNARY[o]);
      add("delete " + a + "[0];", "unary delete");
      add("[" + POOL[q] + "][0]++;", "update ++");
      add("++[" + POOL[q] + "][0];", "update ++");
      add("[" + POOL[q] + "][0]--;", "update --");
      add("--[" + POOL[q] + "][0];", "update --");
      for (o = 0; o < BINARY.length; o++) {
        for (w = 0; w < pairs.length; w++) {
          add(pairs[w][0] + " " + BINARY[o] + " " + pairs[w][1] + ";", "binary " + BINARY[o]);
        }
      }
      for (o = 0; o < ASSIGN.length; o++) {
        for (w = 0; w < pairs.length; w++) {
          add("[" + POOL[q] + "][0] " + ASSIGN[o] + " " + pairs[w][1] + ";", "assign " + ASSIGN[o]);
        }
      }
      add(a + " ? " + b + " : " + a + ";", "conditional");
      add("[..." + a + "];", "spread array");
      add("[..." + a + ", ..." + b + "];", "spread array");
      add("({..." + a + "});", "spread object");
      add("(function (x) { return x; })(..." + a + ");", "spread call");
      add(a + "?.a;", "optional");
      add(a + "?.[0];", "optional");
      add(a + "?.(" + POOL[(q + 1) % n] + ");", "optional call");
    }
  }

  // Add the calls of the own members of holder (methods, getters, and
  // setters). objCode is the receiver expression.
  function addMembers(holder, objCode) {
    var keys = ownKeys(holder), q, d, lists, l;
    for (q = 0; q < keys.length; q++) {
      if (typeof keys[q] === "string" && SKIP_KEYS.hasOwnProperty(keys[q])) continue;
      try { d = gopd(holder, keys[q]); } catch (e) { continue; }
      if (!d) continue;
      var target = access(objCode, keys[q]);
      var key = objCode + " | " + (typeof keys[q] === "string" ? keys[q] : symbolExpr(keys[q]));
      if ("value" in d) {
        if (typeof d.value !== "function" || d.value === out) continue;
        lists = argLists(d.value.length);
        for (l = 0; l < lists.length; l++) add(target + "(" + lists[l] + ");", key);
      } else {
        // Mode texts has no getter (it takes no argument), and a setter
        // gets the texts
        if (d.get && MODE !== "texts") add(target + ";", key);
        if (d.set) {
          var vals = (MODE === "texts") ? argLists(1) : POOL;
          for (l = 0; l < vals.length; l++) add(target + " = " + vals[l] + ";", key + " =");
        }
      }
    }
  }

  // The members of the prototype chain of value x (receiver expression e):
  // the prototype own of its constructor, and the prototypes of no
  // constructor with a receiver
  function addChain(x, e, own) {
    var p;
    try { p = gpo(Object(x)); } catch (er) { p = null; }
    while (p) {
      if (p === own || !isGlobalProto(p)) addMembers(p, e);
      try { p = gpo(p); } catch (er2) { p = null; }
    }
  }

  function addAll() {
    for (i = 0; i < globals.length; i++) {
      name = globals[i][0]; v = globals[i][1];
      var lists2;
      if (typeof v === "function") {
        lists2 = argLists(v.length);
        for (j = 0; j < lists2.length; j++) add(name + "(" + lists2[j] + ");", name + " | ()");
        // `new` for each function: a constructor can have no prototype
        for (j = 0; j < lists2.length; j++) add("new " + name + "(" + lists2[j] + ");", name + " | new");
        var h = v;
        while (h && h !== Function.prototype && h !== Object.prototype) {
          addMembers(h, name);
          try { h = gpo(h); } catch (e) { h = null; }
        }
        if (isConstructor(v)) {
          // Mode texts uses only the first receiver of a constructor
          var recv = receivers[name];
          var nrecv = (MODE === "texts" && recv.length > 1) ? 1 : recv.length;
          for (k = 0; k < nrecv; k++) addChain(recv[k][1], recvExpr(recv[k][0]), v.prototype);
        }
      } else {
        addMembers(v, name);
      }
    }
    // The members of the iterator prototypes (no constructor has them)
    for (i = 0; i < iterators.length; i++) addChain(iterators[i][1], iterators[i][0], null);
  }

  try {
    textsOn = true;
    if (MODE === "ops") addOps(); else addAll();
    out("@@CANDIDATES " + (MODE === "check" ? picked : count));
  } catch (e) {
    if (e !== STOP) throw e;
  }
  out("@@DONE");
})((function () { return this; })());
