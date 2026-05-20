// node_modules/uhtml/dist/prod/dom.js
var e;
!(function(e3) {
  e3[e3.None = 0] = "None", e3[e3.Mutable = 1] = "Mutable", e3[e3.Watching = 2] = "Watching", e3[e3.RecursedCheck = 4] = "RecursedCheck", e3[e3.Recursed = 8] = "Recursed", e3[e3.Dirty = 16] = "Dirty", e3[e3.Pending = 32] = "Pending";
})(e || (e = {}));
var t = [];
var n = [];
var { link: s, unlink: i, propagate: r, checkDirty: o, endTracking: l, startTracking: a, shallowPropagate: c } = (function({ update: e3, notify: t2, unwatched: n2 }) {
  let s2 = 0;
  return { link: function(e4, t3) {
    const n3 = t3.depsTail;
    if (void 0 !== n3 && n3.dep === e4) return;
    let i3;
    if (4 & t3.flags && (i3 = void 0 !== n3 ? n3.nextDep : t3.deps, void 0 !== i3 && i3.dep === e4)) return i3.version = s2, void (t3.depsTail = i3);
    const r3 = e4.subsTail;
    if (void 0 !== r3 && r3.version === s2 && r3.sub === t3) return;
    const o3 = t3.depsTail = e4.subsTail = { version: s2, dep: e4, sub: t3, prevDep: n3, nextDep: i3, prevSub: r3, nextSub: void 0 };
    void 0 !== i3 && (i3.prevDep = o3);
    void 0 !== n3 ? n3.nextDep = o3 : t3.deps = o3;
    void 0 !== r3 ? r3.nextSub = o3 : e4.subs = o3;
  }, unlink: i2, propagate: function(e4) {
    let n3, s3 = e4.nextSub;
    e: for (; ; ) {
      const i3 = e4.sub;
      let r3 = i3.flags;
      if (3 & r3 && (60 & r3 ? 12 & r3 ? 4 & r3 ? 48 & r3 || !o2(e4, i3) ? r3 = 0 : (i3.flags = 40 | r3, r3 &= 1) : i3.flags = -9 & r3 | 32 : r3 = 0 : i3.flags = 32 | r3, 2 & r3 && t2(i3), 1 & r3)) {
        const t3 = i3.subs;
        if (void 0 !== t3) {
          e4 = t3, void 0 !== t3.nextSub && (n3 = { value: s3, prev: n3 }, s3 = e4.nextSub);
          continue;
        }
      }
      if (void 0 === (e4 = s3)) {
        for (; void 0 !== n3; ) if (e4 = n3.value, n3 = n3.prev, void 0 !== e4) {
          s3 = e4.nextSub;
          continue e;
        }
        break;
      }
      s3 = e4.nextSub;
    }
  }, checkDirty: function(t3, n3) {
    let s3, i3 = 0;
    e: for (; ; ) {
      const o3 = t3.dep, l2 = o3.flags;
      let a2 = false;
      if (16 & n3.flags) a2 = true;
      else if (17 & ~l2) {
        if (!(33 & ~l2)) {
          void 0 === t3.nextSub && void 0 === t3.prevSub || (s3 = { value: t3, prev: s3 }), t3 = o3.deps, n3 = o3, ++i3;
          continue;
        }
      } else if (e3(o3)) {
        const e4 = o3.subs;
        void 0 !== e4.nextSub && r2(e4), a2 = true;
      }
      if (a2 || void 0 === t3.nextDep) {
        for (; i3; ) {
          --i3;
          const o4 = n3.subs, l3 = void 0 !== o4.nextSub;
          if (l3 ? (t3 = s3.value, s3 = s3.prev) : t3 = o4, a2) {
            if (e3(n3)) {
              l3 && r2(o4), n3 = t3.sub;
              continue;
            }
          } else n3.flags &= -33;
          if (n3 = t3.sub, void 0 !== t3.nextDep) {
            t3 = t3.nextDep;
            continue e;
          }
          a2 = false;
        }
        return a2;
      }
      t3 = t3.nextDep;
    }
  }, endTracking: function(e4) {
    const t3 = e4.depsTail;
    let n3 = void 0 !== t3 ? t3.nextDep : e4.deps;
    for (; void 0 !== n3; ) n3 = i2(n3, e4);
    e4.flags &= -5;
  }, startTracking: function(e4) {
    ++s2, e4.depsTail = void 0, e4.flags = -57 & e4.flags | 4;
  }, shallowPropagate: r2 };
  function i2(e4, t3 = e4.sub) {
    const s3 = e4.dep, i3 = e4.prevDep, r3 = e4.nextDep, o3 = e4.nextSub, l2 = e4.prevSub;
    return void 0 !== r3 ? r3.prevDep = i3 : t3.depsTail = i3, void 0 !== i3 ? i3.nextDep = r3 : t3.deps = r3, void 0 !== o3 ? o3.prevSub = l2 : s3.subsTail = l2, void 0 !== l2 ? l2.nextSub = o3 : void 0 === (s3.subs = o3) && n2(s3), r3;
  }
  function r2(e4) {
    do {
      const n3 = e4.sub, s3 = e4.nextSub, i3 = n3.flags;
      32 == (48 & i3) && (n3.flags = 16 | i3, 2 & i3 && t2(n3)), e4 = s3;
    } while (void 0 !== e4);
  }
  function o2(e4, t3) {
    const n3 = t3.depsTail;
    if (void 0 !== n3) {
      let s3 = t3.deps;
      do {
        if (s3 === e4) return true;
        if (s3 === n3) break;
        s3 = s3.nextDep;
      } while (void 0 !== s3);
    }
    return false;
  }
})({ update: (e3) => "getter" in e3 ? y(e3) : w(e3, e3.value), notify: function e2(t2) {
  const s2 = t2.flags;
  if (!(64 & s2)) {
    t2.flags = 64 | s2;
    const i2 = t2.subs;
    void 0 !== i2 ? e2(i2.sub) : n[h++] = t2;
  }
}, unwatched(e3) {
  if ("getter" in e3) {
    let t2 = e3.deps;
    if (void 0 !== t2) {
      e3.flags = 17;
      do {
        t2 = i(t2, e3);
      } while (void 0 !== t2);
    }
  } else "previousValue" in e3 || D.call(e3);
} });
var u;
var d;
var f = 0;
var p = 0;
var h = 0;
function v(e3) {
  const t2 = u;
  return u = e3, t2;
}
function g(e3) {
  const t2 = d;
  return d = e3, t2;
}
function b(e3) {
  return T.bind({ previousValue: e3, value: e3, subs: void 0, subsTail: void 0, flags: 1 });
}
function x(e3) {
  const t2 = { fn: e3, subs: void 0, subsTail: void 0, deps: void 0, depsTail: void 0, flags: 2 };
  void 0 !== u ? s(t2, u) : void 0 !== d && s(t2, d);
  const n2 = v(t2);
  try {
    t2.fn();
  } finally {
    v(n2);
  }
  return D.bind(t2);
}
function y(e3) {
  const t2 = v(e3);
  a(e3);
  try {
    const t3 = e3.value;
    return t3 !== (e3.value = e3.getter(t3));
  } finally {
    v(t2), l(e3);
  }
}
function w(e3, t2) {
  return e3.flags = 1, e3.previousValue !== (e3.previousValue = t2);
}
function S(e3, t2) {
  if (16 & t2 || 32 & t2 && o(e3.deps, e3)) {
    const t3 = v(e3);
    a(e3);
    try {
      e3.fn();
    } finally {
      v(t3), l(e3);
    }
    return;
  }
  32 & t2 && (e3.flags = -33 & t2);
  let n2 = e3.deps;
  for (; void 0 !== n2; ) {
    const e4 = n2.dep, t3 = e4.flags;
    64 & t3 && S(e4, e4.flags = -65 & t3), n2 = n2.nextDep;
  }
}
function k() {
  for (; p < h; ) {
    const e3 = n[p];
    n[p++] = void 0, S(e3, e3.flags &= -65);
  }
  p = 0, h = 0;
}
function T(...e3) {
  if (!e3.length) {
    const e4 = this.value;
    if (16 & this.flags && w(this, e4)) {
      const e5 = this.subs;
      void 0 !== e5 && c(e5);
    }
    return void 0 !== u && s(this, u), e4;
  }
  {
    const t2 = e3[0];
    if (this.value !== (this.value = t2)) {
      this.flags = 17;
      const e4 = this.subs;
      void 0 !== e4 && (r(e4), f || k());
    }
  }
}
function D() {
  let e3 = this.deps;
  for (; void 0 !== e3; ) e3 = i(e3, this);
  const t2 = this.subs;
  void 0 !== t2 && i(t2), this.flags = 0;
}
var O = { greedy: false };
var $ = (e3) => {
  t.push(v(void 0));
  try {
    return e3();
  } finally {
    v(t.pop());
  }
};
var W = class {
  constructor(e3, t2) {
    this._ = e3(t2);
  }
  get value() {
    return this._();
  }
  set value(e3) {
    this._(e3);
  }
  peek() {
    return $(this._);
  }
  valueOf() {
    return this.value;
  }
};
var E = class extends W {
  constructor(e3) {
    super(b, [e3]);
  }
  get value() {
    return super.value[0];
  }
  set value(e3) {
    super.value = [e3];
  }
  peek() {
    return super.peek()[0];
  }
};
var R = (e3, { greedy: t2 = false } = O) => t2 ? new E(e3) : new W(b, e3);
var _ = (e3) => {
  R = e3;
};
var { isArray: j } = Array;
var { assign: F, defineProperties: P, entries: B, freeze: J } = Object;
var V = class {
  #e;
  constructor(e3) {
    this.#e = e3;
  }
  valueOf() {
    return this.#e;
  }
  toString() {
    return String(this.#e);
  }
};
var H = (e3) => document.createComment(e3);
var q = 42;
var G = /* @__PURE__ */ new Set(["plaintext", "script", "style", "textarea", "title", "xmp"]);
var I = /* @__PURE__ */ new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "keygen", "link", "menuitem", "meta", "param", "source", "track", "wbr"]);
var K = J({});
var Q = J([]);
var U = (e3, t2) => (e3.children === Q && (e3.children = []), e3.children.push(t2), t2.parent = e3, t2);
var X = (e3, t2, n2) => {
  e3.props === K && (e3.props = {}), e3.props[t2] = n2;
};
var Y = (e3, t2, n2) => {
  e3 !== t2 && n2.push(e3);
};
var Z = class {
  constructor(e3) {
    this.type = e3, this.parent = null;
  }
  toJSON() {
    return [this.type, this.data];
  }
};
var ee = class extends Z {
  constructor(e3) {
    super(8), this.data = e3;
  }
  toString() {
    return `<!--${this.data}-->`;
  }
};
var te = class extends Z {
  constructor(e3) {
    super(10), this.data = e3;
  }
  toString() {
    return `<!${this.data}>`;
  }
};
var ne = class extends Z {
  constructor(e3) {
    super(3), this.data = e3;
  }
  toString() {
    return this.data;
  }
};
var se = class extends Z {
  constructor() {
    super(q), this.name = "template", this.props = K, this.children = Q;
  }
  toJSON() {
    const e3 = [q];
    return Y(this.props, K, e3), Y(this.children, Q, e3), e3;
  }
  toString() {
    let e3 = "";
    for (const t2 in this.props) {
      const n2 = this.props[t2];
      null != n2 && ("boolean" == typeof n2 ? n2 && (e3 += ` ${t2}`) : e3 += ` ${t2}="${n2}"`);
    }
    return `<template${e3}>${this.children.join("")}</template>`;
  }
};
var ie = class extends Z {
  constructor(e3, t2 = false) {
    super(1), this.name = e3, this.xml = t2, this.props = K, this.children = Q;
  }
  toJSON() {
    const e3 = [1, this.name, +this.xml];
    return Y(this.props, K, e3), Y(this.children, Q, e3), e3;
  }
  toString() {
    const { xml: e3, name: t2, props: n2, children: s2 } = this, { length: i2 } = s2;
    let r2 = `<${t2}`;
    for (const t3 in n2) {
      const s3 = n2[t3];
      null != s3 && ("boolean" == typeof s3 ? s3 && (r2 += e3 ? ` ${t3}=""` : ` ${t3}`) : r2 += ` ${t3}="${s3}"`);
    }
    if (i2) {
      r2 += ">";
      for (let n3 = !e3 && G.has(t2), o2 = 0; o2 < i2; o2++) r2 += n3 ? s2[o2].data : s2[o2];
      r2 += `</${t2}>`;
    } else r2 += e3 ? " />" : I.has(t2) ? ">" : `></${t2}>`;
    return r2;
  }
};
var re = class extends Z {
  constructor() {
    super(11), this.name = "#fragment", this.children = Q;
  }
  toJSON() {
    const e3 = [11];
    return Y(this.children, Q, e3), e3;
  }
  toString() {
    return this.children.join("");
  }
};
var oe = "\0";
var le = `"${oe}"`;
var ae = `'${oe}'`;
var ce = /\x00|<[^><\s]+/g;
var ue = /([^\s/>=]+)(?:=(\x00|(?:(['"])[\s\S]*?\3)))?/g;
var de = (e3, t2, n2, s2, i2) => [t2, n2, s2];
var fe = (e3) => {
  const t2 = [];
  for (; e3.parent; ) {
    switch (e3.type) {
      case q:
      case 1:
        "template" === e3.name && t2.push(-1);
    }
    t2.push(e3.parent.children.indexOf(e3)), e3 = e3.parent;
  }
  return t2;
};
var pe = (e3, t2) => {
  do {
    e3 = e3.parent;
  } while (t2.has(e3));
  return e3;
};
var he = (e3, t2) => t2 < 0 ? e3.content : e3.childNodes[t2];
var ve = (e3, t2) => t2.reduceRight(he, e3);
var ge;
var be = false;
var me = ({ firstChild: e3, lastChild: t2 }) => {
  const n2 = ge || (ge = document.createRange());
  return n2.setStartAfter(e3), n2.setEndAfter(t2), n2.deleteContents(), e3;
};
var xe = (e3, t2) => be && 11 === e3.nodeType ? 1 / t2 < 0 ? t2 ? me(e3) : e3.lastChild : t2 ? e3.valueOf() : e3.firstChild : e3;
var ye = /* @__PURE__ */ Symbol("nodes");
var we = { get() {
  return this.firstChild.parentNode;
} };
var Se = { value(e3) {
  me(this).replaceWith(e3);
} };
var ke = { value() {
  me(this).remove();
} };
var Ce = { value() {
  const { parentNode: e3 } = this;
  if (e3 === this) this[ye] === Q && (this[ye] = [...this.childNodes]);
  else {
    if (e3) {
      let { firstChild: e4, lastChild: t2 } = this;
      for (this[ye] = [e4]; e4 !== t2; ) this[ye].push(e4 = e4.nextSibling);
    }
    this.replaceChildren(...this[ye]);
  }
  return this;
} };
function Te(e3) {
  const t2 = H("<>"), n2 = H("</>");
  return e3.replaceChildren(t2, ...e3.childNodes, n2), be = true, P(e3, { [ye]: { writable: true, value: Q }, firstChild: { value: t2 }, lastChild: { value: n2 }, parentNode: we, valueOf: Ce, replaceWith: Se, remove: ke });
}
Te.prototype = DocumentFragment.prototype;
var De = 16;
var Oe = 32768;
var Ne = ((e3 = globalThis.document) => {
  let t2, n2 = e3.createElement("template");
  return (s2, i2 = false) => {
    if (i2) return t2 || (t2 = e3.createRange(), t2.selectNodeContents(e3.createElementNS("http://www.w3.org/2000/svg", "svg"))), t2.createContextualFragment(s2);
    n2.innerHTML = s2;
    const r2 = n2.content;
    return n2 = n2.cloneNode(false), r2;
  };
})(document);
var $e = /* @__PURE__ */ Symbol("ref");
var We = (e3, t2) => {
  for (const [n2, s2] of B(t2)) {
    const t3 = "role" === n2 ? n2 : `aria-${n2.toLowerCase()}`;
    null == s2 ? e3.removeAttribute(t3) : e3.setAttribute(t3, s2);
  }
};
var Ae = (e3) => (t2, n2) => {
  null == n2 ? t2.removeAttribute(e3) : t2.setAttribute(e3, n2);
};
var Ee = (e3, t2) => {
  e3[ye] = ((e4, t3, n2, s2) => {
    const i2 = s2.parentNode, r2 = t3.length;
    let o2 = e4.length, l2 = r2, a2 = 0, c2 = 0, u2 = null;
    for (; a2 < o2 || c2 < l2; ) if (o2 === a2) {
      const e5 = l2 < r2 ? c2 ? n2(t3[c2 - 1], -0).nextSibling : n2(t3[l2], 0) : s2;
      for (; c2 < l2; ) i2.insertBefore(n2(t3[c2++], 1), e5);
    } else if (l2 === c2) for (; a2 < o2; ) u2 && u2.has(e4[a2]) || n2(e4[a2], -1).remove(), a2++;
    else if (e4[a2] === t3[c2]) a2++, c2++;
    else if (e4[o2 - 1] === t3[l2 - 1]) o2--, l2--;
    else if (e4[a2] === t3[l2 - 1] && t3[c2] === e4[o2 - 1]) {
      const s3 = n2(e4[--o2], -0).nextSibling;
      i2.insertBefore(n2(t3[c2++], 1), n2(e4[a2++], -0).nextSibling), i2.insertBefore(n2(t3[--l2], 1), s3), e4[o2] = t3[l2];
    } else {
      if (!u2) {
        u2 = /* @__PURE__ */ new Map();
        let e5 = c2;
        for (; e5 < l2; ) u2.set(t3[e5], e5++);
      }
      const s3 = u2.get(e4[a2]) ?? -1;
      if (s3 < 0) n2(e4[a2++], -1).remove();
      else if (c2 < s3 && s3 < l2) {
        let r3 = a2, d2 = 1;
        for (; ++r3 < o2 && r3 < l2 && u2.get(e4[r3]) === s3 + d2; ) d2++;
        if (d2 > s3 - c2) {
          const r4 = n2(e4[a2], 0);
          for (; c2 < s3; ) i2.insertBefore(n2(t3[c2++], 1), r4);
        } else i2.replaceChild(n2(t3[c2++], 1), n2(e4[a2++], -1));
      } else a2++;
    }
    return t3;
  })(e3[ye] || Q, t2, xe, e3);
};
var Me = /* @__PURE__ */ new WeakMap();
var Re = (e3, t2) => {
  const n2 = "object" == typeof t2 ? t2 ?? e3 : ((e4, t3) => {
    let n3 = Me.get(e4);
    return n3 ? n3.data = t3 : Me.set(e4, n3 = document.createTextNode(t3)), n3;
  })(e3, t2), s2 = e3[ye] ?? e3;
  n2 !== s2 && s2.replaceWith(xe(e3[ye] = n2, 1));
};
var Le = (e3, t2) => {
  Re(e3, t2 instanceof W ? t2.value : t2);
};
var _e = ({ dataset: e3 }, t2) => {
  for (const [n2, s2] of B(t2)) null == s2 ? delete e3[n2] : e3[n2] = s2;
};
var je = /* @__PURE__ */ new Map();
var Fe = (e3) => {
  let t2 = je.get(e3);
  return t2 || je.set(e3, t2 = Pe(e3)), t2;
};
var Pe = (e3) => (t2, n2) => {
  t2[e3] = n2;
};
var Be = (e3, t2) => {
  for (const [n2, s2] of B(t2)) Ae(n2)(e3, s2);
};
var Je = (e3, t2, n2) => n2 ? (n3, s2) => {
  const i2 = n3[t2];
  i2?.length && n3.removeEventListener(e3, ...i2), s2 && n3.addEventListener(e3, ...s2), n3[t2] = s2;
} : (n3, s2) => {
  const i2 = n3[t2];
  i2 && n3.removeEventListener(e3, i2), s2 && n3.addEventListener(e3, s2), n3[t2] = s2;
};
var Ve = (e3) => (t2, n2) => {
  t2.toggleAttribute(e3, !!n2);
};
var ze = false;
var He = true;
var qe = (e3) => {
  He = e3;
};
var Ge = () => He;
var Ie = (e3) => xe(e3.n ? e3.update(e3) : e3.valueOf(false), 1);
var Ke = (e3, t2) => {
  const n2 = [], s2 = e3.length, i2 = t2.length;
  for (let r2, o2, l2 = 0, a2 = 0; a2 < i2; a2++) r2 = t2[a2], n2[a2] = l2 < s2 && (o2 = e3[l2++]).t === r2.t ? (t2[a2] = o2).update(r2) : r2.valueOf(false);
  return n2;
};
var Qe = (e3, t2, n2) => {
  const s2 = R, i2 = n2.length;
  let r2 = 0;
  _((e4) => r2 < i2 ? n2[r2++] : n2[r2++] = e4 instanceof W ? e4 : s2(e4));
  const o2 = Ge();
  o2 && qe(!o2);
  try {
    return e3(t2, Ze);
  } finally {
    o2 && qe(o2), _(s2);
  }
};
var Ue = (e3, t2) => (e3.t === t2.t ? e3.update(t2) : (e3.n.replaceWith(Ie(t2)), e3 = t2), e3);
var Xe = (e3, t2, n2) => {
  let s2, i2 = [], r2 = [De, null, n2], o2 = true;
  return x(() => {
    if (o2) o2 = false, s2 = Qe(t2, n2, i2), i2.length || (i2 = Q), s2 ? (e3.replaceWith(Ie(s2)), r2[1] = s2) : e3.remove();
    else {
      const e4 = Qe(t2, n2, i2);
      s2 && Ue(s2, e4) === e4 && (r2[2] = s2 = e4);
    }
  }), r2;
};
var Ye = /* @__PURE__ */ Symbol();
var Ze = {};
var et = class _et {
  constructor(e3, t2) {
    this.t = e3, this.v = t2, this.n = null, this.k = -1;
  }
  valueOf(e3 = Ge()) {
    const [t2, n2, s2] = this.t, i2 = document.importNode(t2, true), r2 = this.v;
    let o2, l2, a2, c2 = r2.length, u2 = Q;
    if (0 < c2) {
      for (u2 = n2.slice(0); c2--; ) {
        const [t3, s3, d3] = n2[c2], f3 = r2[c2];
        if (l2 !== t3 && (o2 = ve(i2, t3), l2 = t3), d3 & De) {
          const e4 = o2[Ye] || (o2[Ye] = {});
          if (d3 === De) {
            for (const { name: t4, value: n3 } of o2.attributes) e4[t4] ??= n3;
            e4.children ??= [...o2.content.childNodes], u2[c2] = Xe(o2, f3, e4);
          } else s3(e4, f3), u2[c2] = [d3, s3, e4];
        } else {
          let t4 = true;
          e3 || !(8 & d3) || d3 & Oe || (1 & d3 ? (t4 = false, f3.length && s3(o2, f3[0] instanceof _et ? Ke(Q, f3) : f3)) : f3 instanceof _et && (t4 = false, s3(o2, Ie(f3)))), t4 && (512 === d3 ? this.k = c2 : (16384 === d3 && (a2 ??= /* @__PURE__ */ new Set()).add(o2), s3(o2, f3))), u2[c2] = [d3, s3, f3, o2], e3 && 8 & d3 && o2.remove();
        }
      }
      a2 && ((e4) => {
        for (const t3 of e4) {
          const e5 = t3[$e];
          "function" == typeof e5 ? e5(t3) : e5 instanceof W ? e5.value = t3 : e5 && (e5.current = t3);
        }
      })(a2);
    }
    const { childNodes: d2 } = i2, f2 = d2.length, p2 = 1 === f2 ? d2[0] : f2 ? Te(i2) : i2;
    return this.v = u2, this.n = p2, -1 < this.k && s2.set(u2[this.k][2], p2, this), p2;
  }
  update(e3) {
    const t2 = this.k, n2 = this.v, s2 = e3.v;
    if (-1 < t2 && n2[t2][2] !== s2[t2]) return ((e4, t3) => e4.t[2].get(t3)?.update(e4) ?? e4.valueOf(false))(e3, s2[t2]);
    let { length: i2 } = n2;
    for (; i2--; ) {
      const e4 = n2[i2], [t3, r2, o2] = e4;
      if (512 === t3) continue;
      let l2 = s2[i2];
      if (t3 & De) if (t3 === De) {
        const t4 = l2(o2, Ze);
        r2 && Ue(r2, t4) === t4 && (e4[2] = t4);
      } else r2(o2, l2);
      else {
        let n3 = l2;
        if (1 & t3) {
          if (8 & t3) l2.length && l2[0] instanceof _et && (n3 = Ke(o2, l2));
          else if (256 & t3 && l2[0] === o2[0]) continue;
        } else if (8 & t3) if (t3 & Oe) {
          if (l2 === o2) {
            r2(e4[3], n3);
            continue;
          }
        } else o2 instanceof _et && (l2 = Ue(o2, l2), n3 = l2.n);
        l2 !== o2 && (e4[2] = l2, r2(e4[3], n3));
      }
    }
    return this.n;
  }
};
var tt = /* @__PURE__ */ new WeakMap();
var nt = class extends Map {
  constructor() {
    super()._ = new FinalizationRegistry((e3) => this.delete(e3));
  }
  get(e3) {
    const t2 = super.get(e3)?.deref();
    return t2 && tt.get(t2);
  }
  set(e3, t2, n2) {
    tt.set(t2, n2), this._.register(t2, e3), super.set(e3, new WeakRef(t2));
  }
};
var st = (({ Comment: e3 = ee, DocumentType: t2 = te, Text: n2 = ne, Fragment: s2 = re, Element: i2 = ie, Component: r2 = se, update: o2 = de }) => (l2, a2, c2) => {
  const u2 = l2.join(oe).trim(), d2 = /* @__PURE__ */ new Set(), f2 = [];
  let p2 = new s2(), h2 = 0, v2 = 0, g2 = 0, b2 = Q;
  for (const s3 of u2.matchAll(ce)) {
    if (0 < v2) {
      v2--;
      continue;
    }
    const l3 = s3[0], m = s3.index;
    if (h2 < m && U(p2, new n2(u2.slice(h2, m))), l3 === oe) {
      "table" === p2.name && (p2 = U(p2, new i2("tbody", c2)), d2.add(p2));
      const t3 = U(p2, new e3("\u25E6"));
      f2.push(o2(t3, 8, fe(t3), "", a2[g2++])), h2 = m + 1;
    } else if (l3.startsWith("<!")) {
      const n3 = u2.indexOf(">", m + 2);
      if ("-->" === u2.slice(n3 - 2, n3 + 1)) {
        const t3 = u2.slice(m + 4, n3 - 2);
        "!" === t3[0] && U(p2, new e3(t3.slice(1).replace(/!$/, "")));
      } else U(p2, new t2(u2.slice(m + 2, n3)));
      h2 = n3 + 1;
    } else if (l3.startsWith("</")) {
      const e4 = u2.indexOf(">", m + 2);
      c2 && "svg" === p2.name && (c2 = false), p2 = pe(p2, d2), h2 = e4 + 1;
    } else {
      const e4 = m + l3.length, t3 = u2.indexOf(">", e4), s4 = l3.slice(1);
      let x2 = s4;
      if (s4 === oe ? (x2 = "template", p2 = U(p2, new r2()), b2 = fe(p2).slice(1), f2.push(o2(p2, q, b2, "", a2[g2++]))) : (c2 || (x2 = x2.toLowerCase(), "table" !== p2.name || "tr" !== x2 && "td" !== x2 || (p2 = U(p2, new i2("tbody", c2)), d2.add(p2)), "tbody" === p2.name && "td" === x2 && (p2 = U(p2, new i2("tr", c2)), d2.add(p2))), p2 = U(p2, new i2(x2, !!c2 && "svg" !== x2)), b2 = Q), e4 < t3) {
        let n3 = false;
        for (const [s5, i3, r3] of u2.slice(e4, t3).matchAll(ue)) if (r3 === oe || r3 === le || r3 === ae || (n3 = i3.endsWith(oe))) {
          const e5 = b2 === Q ? b2 = fe(p2) : b2;
          f2.push(o2(p2, 2, e5, n3 ? i3.slice(0, -1) : i3, a2[g2++])), n3 = false, v2++;
        } else X(p2, i3, !r3 || r3.slice(1, -1));
        b2 = Q;
      }
      h2 = t3 + 1;
      const y2 = 0 < t3 && "/" === u2[t3 - 1];
      if (c2) y2 && (p2 = p2.parent);
      else if (y2 || I.has(x2)) p2 = y2 ? pe(p2, d2) : p2.parent;
      else if ("svg" === x2) c2 = true;
      else if (G.has(x2)) {
        const e5 = u2.indexOf(`</${s4}>`, h2), t4 = u2.slice(h2, e5);
        t4.trim() === oe ? (v2++, f2.push(o2(p2, 3, fe(p2), "", a2[g2++]))) : U(p2, new n2(t4)), p2 = p2.parent, h2 = e5 + s4.length + 3, v2++;
        continue;
      }
    }
  }
  return h2 < u2.length && U(p2, new n2(u2.slice(h2))), [p2, f2];
})({ Comment: ee, DocumentType: te, Text: ne, Fragment: re, Element: ie, Component: se, update: (e3, t2, n2, s2, i2) => {
  switch (t2) {
    case q:
      return [n2, i2, De];
    case 8:
      return j(i2) ? [n2, Ee, 9] : i2 instanceof V ? [n2, (r2 = e3.xml, (e4, t3) => {
        const n3 = e4[$e] ?? (e4[$e] = {});
        n3.v !== t3 && (n3.f = Te(Ne(t3, r2)), n3.v = t3), Re(e4, n3.f);
      }), 8192] : i2 instanceof W ? [n2, Le, 32776] : [n2, Re, 8];
    case 3:
      return [n2, Fe("textContent"), 2048];
    case 2: {
      const t3 = e3.type === q;
      switch (s2.at(0)) {
        case "@": {
          const e4 = j(i2);
          return [n2, Je(s2.slice(1), Symbol(s2), e4), e4 ? 257 : 256];
        }
        case "?":
          return [n2, Ve(s2.slice(1)), 4096];
        case ".":
          return "..." === s2 ? [n2, t3 ? F : Be, t3 ? 144 : 128] : [n2, Pe(s2.slice(1)), t3 ? 80 : 64];
        default:
          return t3 ? [n2, Pe(s2), 1040] : "aria" === s2 ? [n2, We, 2] : "data" !== s2 || /^object$/i.test(e3.name) ? "key" === s2 ? [n2, ze = true, 512] : "ref" === s2 ? [n2, Fe($e), 16384] : s2.startsWith("on") ? [n2, Fe(s2.toLowerCase()), 64] : [n2, Ae(s2), 4] : [n2, _e, 32];
      }
    }
  }
  var r2;
} });
var it = (e3, t2 = /* @__PURE__ */ new WeakMap()) => (n2, ...s2) => {
  let i2 = t2.get(n2);
  return i2 || (i2 = st(n2, s2, e3), i2.push((() => {
    const e4 = ze;
    return ze = false, e4;
  })() ? new nt() : null), i2[0] = Ne(i2[0].toString(), e3), t2.set(n2, i2)), new et(i2, s2);
};
var rt = it(false);
var ot = it(true);
var lt = /* @__PURE__ */ new WeakMap();
function at(e3, ...t2) {
  const n2 = rt.apply(null, arguments);
  return Ge() ? n2.valueOf(true) : n2;
}
var ut = (e3, t2) => {
  const n2 = lt.get(e3);
  if (n2 && n2[0](), "function" == typeof t2) {
    let i2;
    qe(false);
    const r2 = (function(e4) {
      const t3 = { deps: void 0, depsTail: void 0, subs: void 0, subsTail: void 0, flags: 0 };
      void 0 !== d && s(t3, d);
      const n3 = v(void 0), i3 = g(t3);
      try {
        e4();
      } finally {
        g(i3), v(n3);
      }
      return D.bind(t3);
    })(() => {
      i2 = t2();
    });
    if (n2 && n2[1].t === i2.t) n2[1].update(i2);
    else {
      const t3 = i2.valueOf(false);
      e3.replaceChildren(t3);
    }
    lt.set(e3, [r2, i2]);
  } else qe(true), lt.delete(e3), e3.replaceChildren(t2 instanceof et ? Ie(t2) : xe(t2, 1));
  return e3;
};

// src/narraitor/agent/ui/app.ts
var SIDEBAR_HIDDEN_STORAGE_KEY = "narraitor.flow.sidebarHidden";
var PANE_WIDTH_STORAGE_KEY = "narraitor.flow.runsPaneWidth";
var MIN_TIMELINE_PANE_WIDTH = 360;
var MIN_INSPECTOR_PANE_WIDTH = 360;
var PANE_RESIZE_STEP = 32;
var RUN_LIST_LIMIT = 20;
var EVENT_LIST_LIMIT = 1e3;
var state = {
  sessions: [],
  runs: [],
  events: [],
  selectedSessionId: null,
  selectedRunId: null,
  runDetail: null,
  collapsedEvents: /* @__PURE__ */ new Set(),
  expandedBatches: /* @__PURE__ */ new Set(),
  collapsedBatches: /* @__PURE__ */ new Set(),
  inspectorHidden: false,
  sidebarHidden: localStorage.getItem(SIDEBAR_HIDDEN_STORAGE_KEY) === "true",
  autoRefresh: true,
  playingRunId: null,
  voiceoverMenuKey: null,
  retryMenuRunId: null,
  retryingRunIds: /* @__PURE__ */ new Set(),
  retryErrors: /* @__PURE__ */ new Map()
};
var activeVoiceover = null;
var refreshInFlight = false;
var paneResizeActive = false;
var nodes = {
  shell: requiredElement(".shell", HTMLElement),
  sidebar: requiredElement(".sidebar", HTMLElement),
  sidebarToggle: requiredElement("#sidebar-toggle", HTMLButtonElement),
  sessions: requiredElement("#sessions", HTMLElement),
  runs: requiredElement("#runs", HTMLElement),
  summary: requiredElement("#summary", HTMLElement),
  currentSession: requiredElement("#current-session", HTMLElement),
  sessionFilter: requiredElement("#session-filter", HTMLInputElement),
  refresh: requiredElement("#refresh", HTMLButtonElement),
  autoRefresh: requiredElement("#auto-refresh", HTMLButtonElement),
  closeInspector: requiredElement("#close-inspector", HTMLButtonElement),
  contentGrid: requiredElement(".content-grid", HTMLElement),
  paneResizer: requiredElement("#pane-resizer", HTMLElement),
  inspector: requiredElement(".inspector", HTMLElement),
  inspectorSubtitle: requiredElement("#inspector-subtitle", HTMLElement),
  runDetail: requiredElement("#run-detail", HTMLElement)
};
restorePaneWidth();
updateSidebarVisibility();
async function api(path) {
  const response = await fetch(path, { headers: { accept: "application/json" } });
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}`);
  }
  const payload = await response.json();
  return payload;
}
async function postApi(path) {
  const response = await fetch(path, { method: "POST", headers: { accept: "application/json" } });
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}: ${await response.text()}`);
  }
  const payload = await response.json();
  return payload;
}
async function refreshAll({
  keepSelection = true
} = {}) {
  if (refreshInFlight) {
    return;
  }
  refreshInFlight = true;
  updateRefreshControls();
  try {
    try {
      state.sessions = await api("/api/playthrough/sessions");
      if (!keepSelection || !state.sessions.some((item) => item.session_id === state.selectedSessionId)) {
        state.selectedSessionId = state.sessions[0]?.session_id ?? null;
        state.selectedRunId = null;
        state.runDetail = null;
        clearExpansionState();
      }
      await refreshSessionData();
    } catch (error) {
      renderLoadError(error);
      return;
    }
    try {
      render();
    } catch (error) {
      renderRenderError(error);
    }
  } finally {
    refreshInFlight = false;
    updateRefreshControls();
  }
}
async function refreshSessionData() {
  const sessionId = state.selectedSessionId;
  if (sessionId === null) {
    state.runs = [];
    state.events = [];
    state.runDetail = null;
    clearExpansionState();
    return;
  }
  const query = `session_id=${encodeURIComponent(sessionId)}`;
  const [runs, events] = await Promise.all([
    api(`/api/playthrough/runs?${query}&limit=${RUN_LIST_LIMIT}`),
    api(`/api/playthrough/events?${query}&limit=${EVENT_LIST_LIMIT}`)
  ]);
  state.runs = runs;
  state.events = events;
  if (!state.selectedRunId || !runs.some((run) => run.run_id === state.selectedRunId)) {
    state.selectedRunId = runs[0]?.run_id ?? null;
  }
  state.runDetail = state.selectedRunId ? await api(
    `/api/playthrough/runs/${encodeURIComponent(state.selectedRunId)}`
  ) : null;
}
function render() {
  updateRefreshControls();
  updateSidebarVisibility();
  nodes.contentGrid.classList.toggle("inspector-hidden", state.inspectorHidden);
  nodes.inspector.classList.toggle("hidden", state.inspectorHidden);
  nodes.paneResizer.classList.toggle("hidden", state.inspectorHidden);
  renderSessions();
  renderSummary();
  renderRuns();
  renderDetail();
}
function renderSessions() {
  const filter = nodes.sessionFilter.value.trim().toLowerCase();
  const sessions = state.sessions.filter(
    (session) => `${session.session_id} ${session.save_id}`.toLowerCase().includes(filter)
  );
  renderView(
    nodes.sessions,
    sessions.length === 0 ? empty("No sessions yet.") : at`${sessions.map(
      (session) => at`
            <button
              type="button"
              class=${sessionItemClass(session)}
              @click=${() => {
        void selectSession(session.session_id);
      }}
            >
              <div class="session-name">${session.session_id}</div>
              <div class="session-meta">
                <span>${session.save_id}</span>
                <span>${session.event_count} events</span>
                <span>${session.run_count} runs</span>
              </div>
            </button>
          `
    )}`
  );
}
async function selectSession(sessionId) {
  state.selectedSessionId = sessionId;
  state.selectedRunId = null;
  state.runDetail = null;
  clearExpansionState();
  await refreshSessionData();
  render();
}
function renderSummary() {
  const session = state.sessions.find((item) => item.session_id === state.selectedSessionId);
  const bufferedEventCount = bufferedEvents().length;
  nodes.currentSession.textContent = session ? `${session.session_id} / ${session.save_id}` : "No session selected";
  const values = [
    ["Events", session?.event_count ?? 0],
    ["Buffered", bufferedEventCount],
    ["Runs", session?.run_count ?? 0],
    ["Last seen", session ? formatTime(session.last_seen_at) : "None"],
    ["Latest reply", session?.latest_response ?? "None"]
  ];
  renderView(
    nodes.summary,
    at`${values.map(
      ([label, value]) => at`
        <div class="metric">
          <div class="metric-label">${label}</div>
          <div class="metric-value" title=${String(value)}>${String(value)}</div>
        </div>
      `
    )}`
  );
}
function renderRuns() {
  if (!state.selectedSessionId) {
    renderView(nodes.runs, empty("Waiting for Skyrim events."));
    return;
  }
  const pendingEvents = bufferedEvents();
  if (state.runs.length === 0 && pendingEvents.length === 0) {
    renderView(nodes.runs, empty("No narration runs for this session yet."));
    return;
  }
  renderView(
    nodes.runs,
    at`${pendingEvents.length > 0 ? bufferingCard(pendingEvents) : ""}
    ${state.runs.map((run) => {
      const batchKey = `batch:${run.run_id}`;
      return at`
        <article
          class=${runCardClass(run, batchKey)}
          data-run-id=${run.run_id}
          data-batch-key=${batchKey}
          data-status=${run.status}
          tabindex="0"
          @click=${() => {
        void selectRun(run.run_id);
      }}
          @keydown=${(event) => {
        handleRunKeydown(event, run.run_id);
      }}
        >
          <div
            class="run-head"
            @click=${(event) => {
        handleBatchHeaderClick(event, run, batchKey);
      }}
          >
            <div class="run-title">${runTitle(run)}</div>
            <div class="run-actions">
              ${voiceoverButton(run, `card-head:${run.run_id}`)} ${statusControl(run)}
            </div>
          </div>
          <div class="run-body">
            <div class="run-meta">
              <span class="chip">${run.event_count} events</span>
              <span class="chip">${newEventCount(run)} new</span>
              <span class="chip">${run.location}</span>
              <span class="chip">${run.game_time}</span>
            </div>
            ${eventList(newEvents(run), run.new_event_start_index, `run:${run.run_id}`)}
            <div class="narration-reply">
              <div class="reply">
                ${run.response_text ?? run.error ?? "Run is still in progress."}
              </div>
              ${voiceoverButton(run, `card-reply:${run.run_id}`)}
            </div>
          </div>
        </article>
      `;
    })}`
  );
}
function bufferingCard(events) {
  const latest = events.at(-1);
  return at`
    <article class="run-card buffering" data-status="buffering">
      <div class="run-head">
        <div class="run-title">${bufferingTitle(events)}</div>
        <div class="run-actions"><span class="chip buffering">buffering</span></div>
      </div>
      <div class="run-body">
        <div class="run-meta">
          <span class="chip">${events.length} pending</span>
          <span class="chip">waiting for narration poll</span>
          <span class="chip">${latest?.location ?? "unknown"}</span>
          <span class="chip">${latest?.game_time ?? "00:00"}</span>
        </div>
        ${rawEventList(events, `buffer:${state.selectedSessionId ?? "session"}`)}
      </div>
    </article>
  `;
}
function bufferingTitle(events) {
  const first = events[0];
  if (first === void 0) {
    return "Buffering events before next narration";
  }
  const suffix = events.length === 1 ? "event" : "events";
  return `Buffering ${events.length} ${suffix}: ${first.event_type}: ${first.search_text}`;
}
async function selectRun(runId) {
  state.selectedRunId = runId;
  state.inspectorHidden = false;
  state.runDetail = await api(
    `/api/playthrough/runs/${encodeURIComponent(runId)}`
  );
  render();
}
function renderDetail() {
  const detail = state.runDetail;
  if (!detail) {
    nodes.inspectorSubtitle.textContent = "Select a run to inspect.";
    nodes.runDetail.className = "run-detail empty";
    renderView(nodes.runDetail, empty("No run selected."));
    return;
  }
  const { run } = detail;
  nodes.inspectorSubtitle.textContent = `${run.run_id.slice(0, 12)} / ${run.status}`;
  nodes.runDetail.className = "run-detail";
  renderView(
    nodes.runDetail,
    at`
      <div class="flow-stack">
        ${flowOverview(run)} ${detail.steps.map((step) => flowStep(step, run))}
      </div>
    `
  );
}
function flowOverview(run) {
  return at`
    <details class="flow-step" .open=${run.status !== "completed"}>
      <summary>
        <span class="step-index">0</span>
        <span class="step-title">Event batch and narrator reply</span>
        <span class="flow-summary-actions">
          ${voiceoverButton(run, `detail-head:${run.run_id}`)} ${statusControl(run)}
        </span>
      </summary>
      <div class="step-body">
        <div class="data-block">
          <h4>New events</h4>
          ${eventList(newEvents(run), run.new_event_start_index, `detail:${run.run_id}`)}
        </div>
        <div class="data-block">
          <div class="data-block-head">
            <h4>Model reply</h4>
            ${voiceoverButton(run, `detail-reply:${run.run_id}`)}
          </div>
          <pre>${run.response_text ?? run.error ?? "No response yet."}</pre>
        </div>
      </div>
    </details>
  `;
}
function flowStep(step, run) {
  return at`
    <details class="flow-step" .open=${run.status !== "completed" && importantStep(step)}>
      <summary>
        <span class="step-index">${step.step_index}</span>
        <span class="step-title">${step.title}</span>
        <span class="step-kind"
          >${step.kind}${step.elapsed_ms === null ? "" : ` / ${step.elapsed_ms} ms`}</span
        >
      </summary>
      <div class="step-body">
        ${flowStepSummary(step)} ${step.kind === "model" ? toolCallSection(step) : ""}
        <div class="split">
          <div class="data-block">
            <h4>Input</h4>
            <pre>${formatPayload(step.input)}</pre>
          </div>
          <div class="data-block">
            <h4>Output</h4>
            <pre>${formatPayload(stepOutputForDisplay(step))}</pre>
          </div>
        </div>
      </div>
    </details>
  `;
}
function flowStepSummary(step) {
  if (step.kind === "selector") {
    return summaryBlock(
      "RAG search query",
      recordValue(step.output, "search_query") ?? step.output
    );
  }
  if (step.kind === "rag") {
    return summaryBlock("RAG evidence", summarizeRag(step.output));
  }
  if (step.kind === "model") {
    return summaryBlock("Model reply", recordValue(step.output, "final_output") ?? "");
  }
  if (step.kind === "prompt") {
    const scratchInput = recordValue(step.output, "scratch_input");
    return summaryBlock("Prompt", {
      scratch_input_chars: typeof scratchInput === "string" ? scratchInput.length : 0
    });
  }
  return "";
}
function summaryBlock(title, value) {
  return at`
    <div class="data-block">
      <h4>${title}</h4>
      <pre>${formatPayload(value)}</pre>
    </div>
  `;
}
function toolCallSection(step) {
  const calls = toolCallsFromStep(step);
  if (calls.length === 0) {
    return "";
  }
  return at`
    <section class="tool-section" aria-label="Tool calls">
      <div class="tool-section-head">
        <h4>Tool calls</h4>
        <span class="tool-count">${calls.length}</span>
      </div>
      <div class="tool-list">
        ${calls.map(
    (call) => at`
            <details class=${call.hasError ? "tool-row error" : "tool-row"} .open=${call.hasError}>
              <summary>
                <span class="tool-index">${call.sequence}</span>
                <span class="tool-name">${call.name}</span>
                <span class="tool-id">${call.callId}</span>
                <span class=${call.hasError ? "tool-status error" : "tool-status"}>
                  ${toolStatus(call)}
                </span>
              </summary>
              <div class="tool-detail">
                <div class="data-block">
                  <h5>Arguments</h5>
                  <pre>${formatPayload(call.arguments)}</pre>
                </div>
                <div class="data-block">
                  <h5>Output</h5>
                  <pre>${formatPayload(call.output ?? "No tool output recorded.")}</pre>
                </div>
              </div>
            </details>
          `
  )}
      </div>
    </section>
  `;
}
function toolCallsFromStep(step) {
  const items = stepNewItems(step);
  const outputsByCallId = /* @__PURE__ */ new Map();
  for (const item of items) {
    if (item["kind"] !== "tool_output") {
      continue;
    }
    const callId = inlineText(item["call_id"]);
    if (callId) {
      outputsByCallId.set(callId, item);
    }
  }
  return items.filter((item) => item["kind"] === "tool_call").map((item, index) => {
    const callId = inlineText(item["call_id"]);
    const outputItem = outputsByCallId.get(callId);
    const output = jsonish(outputItem?.["output"]);
    return {
      sequence: numberValue(item["index"]) ?? index + 1,
      name: inlineText(item["tool_name"] ?? item["title"]) || "unknown tool",
      callId: callId || "no call id",
      arguments: toolCallArguments(item),
      output,
      outputIndex: outputItem ? numberValue(outputItem["index"]) : null,
      hasError: toolOutputHasError(output)
    };
  });
}
function stepNewItems(step) {
  return asRecords(recordValue(step.output, "new_items"));
}
function toolCallArguments(item) {
  const raw = asRecord(item["raw"]);
  return jsonish(raw?.["arguments"] ?? raw?.["input"] ?? raw?.["args"] ?? {});
}
function toolStatus(call) {
  if (call.outputIndex === null) {
    return "pending output";
  }
  return call.hasError ? "error" : "completed";
}
function toolOutputHasError(output) {
  const record = asRecord(output);
  return record !== null && "error" in record;
}
function stepOutputForDisplay(step) {
  if (step.kind !== "model") {
    return step.output;
  }
  const output = asRecord(step.output);
  const items = stepNewItems(step);
  if (output === null || items.length === 0) {
    return step.output;
  }
  const rest = { ...output };
  delete rest["new_items"];
  return {
    ...rest,
    sdk_items_rendered_above: items.length,
    tool_calls_rendered_above: toolCallsFromStep(step).length
  };
}
function voiceoverButton(run, menuKey) {
  if (run.voiceover === null) {
    return "";
  }
  const isPlaying = state.playingRunId === run.run_id;
  const menuOpen = state.voiceoverMenuKey === menuKey;
  return at`
    <span
      class="voiceover-control"
      @click=${(event) => {
    event.stopPropagation();
  }}
    >
      <button
        class=${isPlaying ? "voiceover-button playing" : "voiceover-button"}
        type="button"
        title=${voiceoverTitle(run)}
        @click=${(event) => {
    event.preventDefault();
    event.stopPropagation();
    toggleVoiceover(run);
  }}
      >
        <span class="voiceover-icon">${isPlaying ? "Pause" : "Play"}</span>
        <span class="voiceover-meta">${formatDuration(run.voiceover.duration_ms)}</span>
      </button>
      <button
        class=${menuOpen ? "voiceover-menu-button open" : "voiceover-menu-button"}
        type="button"
        aria-haspopup="menu"
        aria-expanded=${menuOpen ? "true" : "false"}
        title="Voiceover actions"
        @click=${(event) => {
    event.preventDefault();
    event.stopPropagation();
    state.voiceoverMenuKey = menuOpen ? null : menuKey;
    state.retryMenuRunId = null;
    render();
  }}
      >
        v
      </button>
      ${menuOpen ? at`
            <div class="voiceover-menu-popover" role="menu">
              <a
                class="voiceover-download-action"
                role="menuitem"
                href=${run.voiceover.url}
                download=${voiceoverDownloadName(run)}
                @click=${(event) => {
    event.stopPropagation();
    state.voiceoverMenuKey = null;
    render();
  }}
              >
                Download WAV
              </a>
            </div>
          ` : ""}
    </span>
  `;
}
function toggleVoiceover(run) {
  if (run.voiceover === null) {
    return;
  }
  if (state.playingRunId === run.run_id && activeVoiceover !== null) {
    activeVoiceover.pause();
    clearActiveVoiceover();
    render();
    return;
  }
  state.voiceoverMenuKey = null;
  activeVoiceover?.pause();
  const audio = new Audio(run.voiceover.url);
  activeVoiceover = audio;
  state.playingRunId = run.run_id;
  audio.addEventListener("ended", () => {
    if (activeVoiceover === audio) {
      clearActiveVoiceover();
      render();
    }
  });
  audio.addEventListener("error", () => {
    if (activeVoiceover === audio) {
      clearActiveVoiceover();
      render();
    }
  });
  void audio.play().catch(() => {
    if (activeVoiceover === audio) {
      clearActiveVoiceover();
      render();
    }
  });
  render();
}
function clearActiveVoiceover() {
  activeVoiceover = null;
  state.playingRunId = null;
}
function statusControl(run) {
  if (run.status !== "failed") {
    return at`<span class=${statusChipClass(run.status)}>${run.status}</span>`;
  }
  const menuOpen = state.retryMenuRunId === run.run_id;
  const retrying = state.retryingRunIds.has(run.run_id);
  const retryError = state.retryErrors.get(run.run_id);
  return at`
    <span
      class="status-menu"
      @click=${(event) => {
    event.stopPropagation();
  }}
    >
      <button
        class=${retrying ? "chip failed status-button retrying" : "chip failed status-button"}
        type="button"
        aria-haspopup="menu"
        aria-expanded=${menuOpen ? "true" : "false"}
        title="Open failed generation actions"
        @click=${(event) => {
    event.preventDefault();
    event.stopPropagation();
    state.voiceoverMenuKey = null;
    state.retryMenuRunId = menuOpen ? null : run.run_id;
    render();
  }}
      >
        ${retrying ? "retrying" : "failed"}
      </button>
      ${menuOpen ? at`
            <div class="status-menu-popover" role="menu">
              <button
                class="retry-action"
                type="button"
                role="menuitem"
                .disabled=${retrying}
                @click=${(event) => {
    event.preventDefault();
    event.stopPropagation();
    void retryRun(run);
  }}
              >
                ${retrying ? "Retrying..." : "Retry generation"}
              </button>
              ${retryError ? at`<div class="retry-error">${retryError}</div>` : ""}
            </div>
          ` : ""}
    </span>
  `;
}
async function retryRun(run) {
  if (run.status !== "failed" || state.retryingRunIds.has(run.run_id)) {
    return;
  }
  state.retryMenuRunId = null;
  state.retryErrors.delete(run.run_id);
  state.retryingRunIds.add(run.run_id);
  render();
  try {
    const response = await postApi(
      `/api/playthrough/runs/${encodeURIComponent(run.run_id)}/retry`
    );
    state.selectedRunId = response.run_id ?? state.selectedRunId;
    await refreshAll();
  } catch (error) {
    state.retryErrors.set(run.run_id, errorMessage(error));
    state.retryMenuRunId = run.run_id;
  } finally {
    state.retryingRunIds.delete(run.run_id);
    render();
  }
}
function summarizeRag(output) {
  const outputRecord = asRecord(output);
  const result = asRecord(outputRecord?.["result"]);
  const hits = asRecords(result?.["hits"]);
  return {
    skipped: Boolean(outputRecord?.["skipped"] ?? false),
    hit_count: hits.length,
    top_hits: hits.map((hit) => ({
      document_id: hit["document_id"],
      chunk_index: hit["chunk_index"],
      title: hit["title"],
      score: hit["hybrid_score"] ?? hit["score"] ?? hit["distance"],
      text: inlineText(hit["text"] ?? hit["augmented_text"])
    }))
  };
}
function eventList(events, newStartIndex, keyPrefix) {
  if (events.length === 0) {
    return at`
      <div class="event-list">
        <div class="event-row">No new events recorded.</div>
      </div>
    `;
  }
  return at`
    <div class="event-list">
      ${events.map((event, index) => {
    const oneBased = newStartIndex + index;
    const payload = event.payload ?? {};
    const key = eventKey(keyPrefix, oneBased, event);
    return at`
          <details
            class="event-row new"
            data-event-key=${key}
            .open=${isEventExpanded(key)}
            @click=${(mouseEvent) => {
      mouseEvent.stopPropagation();
    }}
            @toggle=${(toggleEvent) => {
      rememberEventOpenState(toggleEvent, key);
    }}
          >
            <summary>
              <strong>${oneBased}. ${event.type}</strong>
              <span>${eventLabel(event, payload)}</span>
            </summary>
            <div class="event-detail">
              <dl>
                <div>
                  <dt>Search</dt>
                  <dd>${event.search_text}</dd>
                </div>
                <div>
                  <dt>Payload</dt>
                  <dd><pre>${formatPayload(payload)}</pre></dd>
                </div>
              </dl>
            </div>
          </details>
        `;
  })}
    </div>
  `;
}
function rawEventList(events, keyPrefix) {
  if (events.length === 0) {
    return at`
      <div class="event-list">
        <div class="event-row">No buffered events.</div>
      </div>
    `;
  }
  return at`
    <div class="event-list">
      ${events.map((event) => {
    const payload = asRecord(event.payload) ?? {};
    const key = rawEventKey(keyPrefix, event);
    return at`
          <details
            class="event-row buffered"
            data-event-key=${key}
            .open=${isEventExpanded(key)}
            @click=${(mouseEvent) => {
      mouseEvent.stopPropagation();
    }}
            @toggle=${(toggleEvent) => {
      rememberEventOpenState(toggleEvent, key);
    }}
          >
            <summary>
              <strong>${event.row_id}. ${event.event_type}</strong>
              <span>${rawEventLabel(event, payload)}</span>
            </summary>
            <div class="event-detail">
              <dl>
                <div>
                  <dt>Search</dt>
                  <dd>${event.search_text}</dd>
                </div>
                <div>
                  <dt>Payload</dt>
                  <dd><pre>${formatPayload(payload)}</pre></dd>
                </div>
              </dl>
            </div>
          </details>
        `;
  })}
    </div>
  `;
}
function handleBatchHeaderClick(event, run, key) {
  event.preventDefault();
  event.stopPropagation();
  toggleBatch(key, run.status);
  void selectRun(run.run_id);
}
function handleRunKeydown(event, runId) {
  if (event.key !== "Enter" && event.key !== " ") {
    return;
  }
  event.preventDefault();
  void selectRun(runId);
}
function isEditableTarget(target) {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return target.isContentEditable || target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement;
}
function handleDocumentKeydown(event) {
  if (event.key.toLowerCase() !== "r" || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || isEditableTarget(event.target)) {
    return;
  }
  event.preventDefault();
  nodes.refresh.click();
}
function toggleBatch(key, status) {
  const wasExpanded = isBatchExpanded(key, status);
  state.expandedBatches.delete(key);
  state.collapsedBatches.delete(key);
  if (wasExpanded) {
    state.collapsedBatches.add(key);
  } else {
    state.expandedBatches.add(key);
  }
}
function rememberEventOpenState(event, key) {
  if (!(event.target instanceof HTMLDetailsElement)) {
    return;
  }
  if (event.target.open) {
    state.collapsedEvents.delete(key);
  } else {
    state.collapsedEvents.add(key);
  }
}
function requestEvents(run) {
  return run.request.events;
}
function newEvents(run) {
  return requestEvents(run).slice(Math.max(0, run.new_event_start_index - 1));
}
function runTitle(run) {
  const events = requestEvents(run);
  const firstNew = events[Math.max(0, run.new_event_start_index - 1)];
  return firstNew ? `${firstNew.type}: ${firstNew.search_text}` : run.run_id;
}
function newEventCount(run) {
  return Math.max(0, requestEvents(run).length - run.new_event_start_index + 1);
}
function bufferedEvents() {
  const events = chronologicalEvents(state.events);
  if (events.length === 0) {
    return [];
  }
  const latestBatchedRowId = latestBatchedEventRowId(events);
  return events.filter((event) => event.row_id > latestBatchedRowId);
}
function chronologicalEvents(events) {
  return [...events].sort((left, right) => left.row_id - right.row_id);
}
function latestBatchedEventRowId(events) {
  if (state.runs.length === 0) {
    return 0;
  }
  const runsByNewest = [...state.runs].sort(
    (left, right) => Date.parse(right.created_at) - Date.parse(left.created_at)
  );
  for (const run of runsByNewest) {
    const rowId = lastNewEventRowId(run, events);
    if (rowId !== null) {
      return rowId;
    }
  }
  return latestEventRowIdAtOrBefore(events, runsByNewest[0]?.created_at) ?? 0;
}
function lastNewEventRowId(run, events) {
  const lastNewEvent = newEvents(run).at(-1);
  if (lastNewEvent === void 0) {
    return null;
  }
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];
    if (event !== void 0 && sameGameplayEvent(event, lastNewEvent)) {
      return event.row_id;
    }
  }
  return null;
}
function sameGameplayEvent(rawEvent, gameplayEvent) {
  return rawEvent.event_type === gameplayEvent.type && rawEvent.search_text === gameplayEvent.search_text && sameTimestamp(rawEvent.time, gameplayEvent.time);
}
function sameTimestamp(left, right) {
  const leftMs = Date.parse(left);
  const rightMs = Date.parse(right);
  if (Number.isFinite(leftMs) && Number.isFinite(rightMs)) {
    return leftMs === rightMs;
  }
  return left === right;
}
function maxEventRowId(events) {
  return Math.max(0, ...events.map((event) => event.row_id));
}
function latestEventRowIdAtOrBefore(events, timestamp) {
  if (timestamp === void 0) {
    return maxEventRowId(events);
  }
  const timestampMs = Date.parse(timestamp);
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];
    if (event !== void 0 && Date.parse(event.time) <= timestampMs) {
      return event.row_id;
    }
  }
  return null;
}
function eventLabel(event, payload) {
  return inlineText(
    payload["description"] ?? payload["title"] ?? payload["new_location"] ?? event.search_text
  );
}
function rawEventLabel(event, payload) {
  return inlineText(
    payload["description"] ?? payload["title"] ?? payload["new_location"] ?? event.search_text
  );
}
function eventKey(prefix, oneBasedIndex, event) {
  return `${prefix}:${oneBasedIndex}:${event.type}:${event.search_text}`;
}
function rawEventKey(prefix, event) {
  return `${prefix}:${event.row_id}:${event.event_type}:${event.search_text}`;
}
function clearExpansionState() {
  state.collapsedEvents.clear();
  state.expandedBatches.clear();
  state.collapsedBatches.clear();
  state.voiceoverMenuKey = null;
  state.retryMenuRunId = null;
  state.retryErrors.clear();
}
function isBatchExpanded(key, status) {
  if (state.expandedBatches.has(key)) {
    return true;
  }
  if (state.collapsedBatches.has(key)) {
    return false;
  }
  return status !== "completed";
}
function isEventExpanded(key) {
  return !state.collapsedEvents.has(key);
}
function importantStep(step) {
  return step.kind === "selector" || step.kind === "rag" || step.kind === "model";
}
function sessionItemClass(session) {
  return `session-item ${session.session_id === state.selectedSessionId ? "active" : ""}`;
}
function runCardClass(run, batchKey) {
  return [
    "run-card",
    run.run_id === state.selectedRunId ? "active" : "",
    isBatchExpanded(batchKey, run.status) ? "" : "collapsed"
  ].filter(Boolean).join(" ");
}
function statusChipClass(status) {
  return `chip ${status}`;
}
function formatPayload(value) {
  if (typeof value === "string") {
    return value;
  }
  return JSON.stringify(value, null, 2);
}
function inlineText(value) {
  if (value === null || value === void 0) {
    return "";
  }
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number" || typeof value === "boolean" || typeof value === "bigint") {
    return String(value);
  }
  return formatPayload(value);
}
function voiceoverTitle(run) {
  if (run.voiceover === null) {
    return "No generated voiceover";
  }
  return `Play generated voiceover (${formatDuration(run.voiceover.duration_ms)})`;
}
function voiceoverDownloadName(run) {
  return `narraitor-${run.run_id}.wav`;
}
function formatDuration(durationMs) {
  const totalSeconds = Math.max(1, Math.round(durationMs / 1e3));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return minutes === 0 ? `${seconds}s` : `${minutes}:${seconds.toString().padStart(2, "0")}`;
}
function formatTime(value) {
  if (!value) {
    return "None";
  }
  return new Intl.DateTimeFormat(void 0, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    month: "short",
    day: "numeric"
  }).format(new Date(value));
}
function empty(text) {
  return at`<div class="empty-state">${text}</div>`;
}
function renderLoadError(error) {
  renderView(nodes.runs, empty(`Could not load flow data: ${errorMessage(error)}`));
}
function renderRenderError(error) {
  console.error(error);
  nodes.runs.replaceChildren(
    textElement("Could not render flow UI. Check the browser console for details.")
  );
}
function renderView(target, view) {
  ut(target, view);
}
function textElement(text) {
  const item = document.createElement("div");
  item.className = "empty-state";
  item.textContent = text;
  return item;
}
function requiredElement(selector, constructor) {
  const element = document.querySelector(selector);
  if (!(element instanceof constructor)) {
    throw new Error(`Missing required UI element: ${selector}`);
  }
  return element;
}
function asRecord(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? value : null;
}
function asRecords(value) {
  return Array.isArray(value) ? value.filter(isRecord) : [];
}
function isRecord(value) {
  return asRecord(value) !== null;
}
function recordValue(value, key) {
  return asRecord(value)?.[key];
}
function jsonish(value) {
  if (typeof value !== "string") {
    return value;
  }
  try {
    return JSON.parse(value);
  } catch {
    return value;
  }
}
function numberValue(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}
function errorMessage(error) {
  return error instanceof Error ? error.message : String(error);
}
function updateRefreshControls() {
  nodes.refresh.classList.toggle("refreshing", refreshInFlight);
  nodes.refresh.title = refreshInFlight ? "Refreshing (R)" : "Refresh now (R)";
  nodes.refresh.setAttribute("aria-label", refreshInFlight ? "Refreshing (R)" : "Refresh now (R)");
  nodes.autoRefresh.classList.toggle("auto-on", state.autoRefresh);
  nodes.autoRefresh.setAttribute("aria-pressed", String(state.autoRefresh));
  nodes.autoRefresh.title = state.autoRefresh ? "Auto-refresh on. Click to pause." : "Auto-refresh paused. Click to resume.";
}
function updateSidebarVisibility() {
  nodes.shell.classList.toggle("sidebar-hidden", state.sidebarHidden);
  nodes.sidebar.setAttribute("aria-hidden", String(state.sidebarHidden));
  nodes.sidebar.toggleAttribute("inert", state.sidebarHidden);
  nodes.sidebarToggle.classList.toggle("sidebar-hidden", state.sidebarHidden);
  nodes.sidebarToggle.setAttribute("aria-expanded", String(!state.sidebarHidden));
  nodes.sidebarToggle.title = state.sidebarHidden ? "Show sessions" : "Hide sessions";
}
function restorePaneWidth() {
  const stored = Number(localStorage.getItem(PANE_WIDTH_STORAGE_KEY));
  if (Number.isFinite(stored) && stored > 0) {
    setRunsPaneWidth(stored, false);
  }
}
function currentRunsPaneWidth() {
  return nodes.runs.getBoundingClientRect().width;
}
function setRunsPaneWidth(width, persist) {
  const nextWidth = clampRunsPaneWidth(width);
  nodes.contentGrid.style.setProperty("--runs-pane-width", `${Math.round(nextWidth)}px`);
  if (persist) {
    localStorage.setItem(PANE_WIDTH_STORAGE_KEY, String(Math.round(nextWidth)));
  }
}
function clampRunsPaneWidth(width) {
  const grid = nodes.contentGrid.getBoundingClientRect();
  const resizer = nodes.paneResizer.getBoundingClientRect();
  const resizerWidth = resizer.width || 10;
  const available = grid.width - resizerWidth;
  const maxWidth = Math.max(MIN_TIMELINE_PANE_WIDTH, available - MIN_INSPECTOR_PANE_WIDTH);
  return Math.min(Math.max(width, MIN_TIMELINE_PANE_WIDTH), maxWidth);
}
function resizePanesToPointer(event, persist) {
  const grid = nodes.contentGrid.getBoundingClientRect();
  setRunsPaneWidth(event.clientX - grid.left, persist);
}
function startPaneResize(event) {
  if (event.button !== 0) {
    return;
  }
  event.preventDefault();
  paneResizeActive = true;
  nodes.paneResizer.setPointerCapture(event.pointerId);
  document.body.classList.add("resizing-panes");
  resizePanesToPointer(event, true);
}
function movePaneResize(event) {
  if (!paneResizeActive) {
    return;
  }
  event.preventDefault();
  resizePanesToPointer(event, true);
}
function finishPaneResize(event) {
  if (!paneResizeActive) {
    return;
  }
  paneResizeActive = false;
  if (nodes.paneResizer.hasPointerCapture(event.pointerId)) {
    nodes.paneResizer.releasePointerCapture(event.pointerId);
  }
  document.body.classList.remove("resizing-panes");
}
function resetPaneWidth() {
  nodes.contentGrid.style.removeProperty("--runs-pane-width");
  localStorage.removeItem(PANE_WIDTH_STORAGE_KEY);
}
function handlePaneResizerKeydown(event) {
  if (event.key === "ArrowLeft") {
    event.preventDefault();
    setRunsPaneWidth(currentRunsPaneWidth() - PANE_RESIZE_STEP, true);
  } else if (event.key === "ArrowRight") {
    event.preventDefault();
    setRunsPaneWidth(currentRunsPaneWidth() + PANE_RESIZE_STEP, true);
  } else if (event.key === "Home") {
    event.preventDefault();
    setRunsPaneWidth(MIN_TIMELINE_PANE_WIDTH, true);
  } else if (event.key === "End") {
    event.preventDefault();
    setRunsPaneWidth(Number.MAX_SAFE_INTEGER, true);
  } else if (event.key === "Escape") {
    event.preventDefault();
    resetPaneWidth();
  }
}
nodes.refresh.addEventListener("click", () => {
  void refreshAll();
});
nodes.autoRefresh.addEventListener("click", () => {
  state.autoRefresh = !state.autoRefresh;
  updateRefreshControls();
});
nodes.sidebarToggle.addEventListener("click", () => {
  state.sidebarHidden = !state.sidebarHidden;
  localStorage.setItem(SIDEBAR_HIDDEN_STORAGE_KEY, String(state.sidebarHidden));
  updateSidebarVisibility();
});
nodes.sessionFilter.addEventListener("input", renderSessions);
nodes.closeInspector.addEventListener("click", () => {
  state.inspectorHidden = !state.inspectorHidden;
  render();
});
nodes.paneResizer.addEventListener("pointerdown", startPaneResize);
document.addEventListener("pointermove", movePaneResize);
document.addEventListener("pointerup", finishPaneResize);
document.addEventListener("pointercancel", finishPaneResize);
document.addEventListener("keydown", handleDocumentKeydown);
nodes.paneResizer.addEventListener("dblclick", resetPaneWidth);
nodes.paneResizer.addEventListener("keydown", handlePaneResizerKeydown);
setInterval(() => {
  if (state.autoRefresh) {
    void refreshAll();
  }
}, 5e3);
void refreshAll({ keepSelection: false });
