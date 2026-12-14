(function (global) {
  "use strict";

  var TAU = Math.PI * 2;

  function clamp(x, a, b) {
    if (a === undefined) a = 0;
    if (b === undefined) b = 1;
    return Math.max(a, Math.min(b, x));
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function seg(t, a, b) {
    if (b === a) return t >= b ? 1 : 0;
    return clamp((t - a) / (b - a), 0, 1);
  }

  function smoothstep(t) {
    var u = clamp(t, 0, 1);
    return u * u * (3 - 2 * u);
  }

  function easeOutCubic(t) {
    return 1 - Math.pow(1 - clamp(t, 0, 1), 3);
  }

  function easeInOutCubic(t) {
    var u = clamp(t, 0, 1);
    return u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2;
  }

  function spring(t, k, z) {
    if (k === undefined) k = 7;
    if (z === undefined) z = 0.35;
    var u = Math.max(0, t);
    return 1 - Math.exp(-z * k * u) * Math.cos(k * Math.sqrt(Math.max(0.01, 1 - z * z)) * u * 1.6);
  }

  function mulberry32(seed) {
    var s = seed | 0;
    return function () {
      s |= 0;
      s = (s + 0x6d2b79f5) | 0;
      var t = Math.imul(s ^ (s >>> 15), 1 | s);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function monotone(keys) {
    if (!Array.isArray(keys) || keys.length === 0) {
      return function () { return 0; };
    }
    var n = keys.length;
    var xs = keys.map(function (k) { return Number(k[0]); });
    var ys = keys.map(function (k) { return Number(k[1]); });
    if (n === 1) {
      return function () { return ys[0]; };
    }
    var d = [];
    var m = new Array(n).fill(0);
    for (var i = 0; i < n - 1; i++) {
      var dx = xs[i + 1] - xs[i];
      d.push(dx === 0 ? 0 : (ys[i + 1] - ys[i]) / dx);
    }
    m[0] = d[0];
    m[n - 1] = d[n - 2];
    for (var j = 1; j < n - 1; j++) {
      m[j] = d[j - 1] * d[j] <= 0 ? 0 : (d[j - 1] + d[j]) / 2;
    }
    for (var k = 0; k < n - 1; k++) {
      if (d[k] === 0) {
        m[k] = 0;
        m[k + 1] = 0;
        continue;
      }
      var a = m[k] / d[k];
      var b = m[k + 1] / d[k];
      var s = a * a + b * b;
      if (s > 9) {
        var scale = 3 / Math.sqrt(s);
        m[k] = scale * a * d[k];
        m[k + 1] = scale * b * d[k];
      }
    }
    return function (t) {
      if (t <= xs[0]) return ys[0];
      if (t >= xs[n - 1]) return ys[n - 1];
      var idx = 0;
      while (idx < n - 2 && t > xs[idx + 1]) idx++;
      var h = xs[idx + 1] - xs[idx];
      if (h === 0) return ys[idx];
      var u = (t - xs[idx]) / h;
      var u2 = u * u;
      var u3 = u2 * u;
      return (
        (2 * u3 - 3 * u2 + 1) * ys[idx] +
        (u3 - 2 * u2 + u) * h * m[idx] +
        (-2 * u3 + 3 * u2) * ys[idx + 1] +
        (u3 - u2) * h * m[idx + 1]
      );
    };
  }

  function track(keys) {
    if (!Array.isArray(keys) || keys.length === 0) {
      return function () { return []; };
    }
    var dim = keys[0][1].length;
    var fns = [];
    for (var j = 0; j < dim; j++) {
      fns.push(
        monotone(
          keys.map(function (k) {
            return [k[0], k[1][j]];
          })
        )
      );
    }
    return function (t) {
      return fns.map(function (fn) { return fn(t); });
    };
  }

  function worldToScreen(wx, wy, cam) {
    var c = cam || {};
    var vw = Number(c.vw || global.innerWidth || 1920);
    var vh = Number(c.vh || global.innerHeight || 1080);
    var cx = Number(c.cx !== undefined ? c.cx : vw * 0.5);
    var cy = Number(c.cy !== undefined ? c.cy : vh * 0.5);
    var zoom = Number(c.zoom !== undefined ? c.zoom : 1);
    return {
      x: (wx - cx) * zoom + vw * 0.5,
      y: (wy - cy) * zoom + vh * 0.5,
      scale: zoom,
    };
  }

  global.__timelines = global.__timelines || {};
  global.EV = Array.isArray(global.EV) ? global.EV : [];

  function emitEvent(t, type, opts) {
    var o = opts || {};
    global.EV.push({
      t: Math.max(0, Number(t) || 0),
      type: String(type || "soft_whoosh"),
      gain: o.gain !== undefined ? Number(o.gain) : 0.45,
      pan: o.pan !== undefined ? clamp(Number(o.pan), -1, 1) : 0,
    });
    global.EV.sort(function (a, b) { return a.t - b.t; });
  }

  function _isReadcheckPass(el) {
    var cur = el;
    while (cur && cur.nodeType === 1) {
      var attr = cur.getAttribute("data-readcheck");
      if (attr === "pass") return true;
      if (attr === "ignore") return "ignore";
      cur = cur.parentElement;
    }
    return false;
  }

  function _effectiveOpacity(el, root) {
    var op = 1.0;
    var cur = el;
    while (cur && cur.nodeType === 1) {
      var cs = global.getComputedStyle(cur);
      if (cs.display === "none" || cs.visibility === "hidden") return 0.0;
      op *= Number(cs.opacity || 1);
      if (op <= 0.25) return op;
      if (cur === root) break;
      cur = cur.parentElement;
    }
    return op;
  }

  function _isClipped(el, rect, root) {
    var cs = global.getComputedStyle(el);
    var isSvg = el instanceof global.SVGElement;
    if (!isSvg) {
      if (cs.overflowX !== "visible" && el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 4) {
        return true;
      }
      if (cs.overflowY !== "visible" && el.clientHeight > 0 && el.scrollHeight > el.clientHeight + 4) {
        return true;
      }
    }
    var cur = el.parentElement;
    while (cur && cur.nodeType === 1 && cur !== global.document.body) {
      var pcs = global.getComputedStyle(cur);
      var ox = pcs.overflowX;
      var oy = pcs.overflowY;
      if (ox !== "visible" || oy !== "visible") {
        var ar = cur.getBoundingClientRect();
        if (ar.width > 0 && ar.height > 0) {
          if (ox !== "visible" && (rect.left < ar.left - 3 || rect.right > ar.right + 3)) {
            return true;
          }
          if (oy !== "visible" && (rect.top < ar.top - 3 || rect.bottom > ar.bottom + 3)) {
            return true;
          }
        }
      }
      if (cur === root) break;
      cur = cur.parentElement;
    }
    return false;
  }

  function collectVisibleTexts(t) {
    if (Number.isFinite(t) && global.__timelines && global.__timelines.main) {
      global.__timelines.main.seek(t);
    }
    var root = global.document.getElementById("root") || global.document.body;
    if (!root) return [];

    var seenEls = new Set();
    var out = [];
    var walker = global.document.createTreeWalker(root, global.NodeFilter.SHOW_TEXT, null);
    var node;
    var autoIdx = 0;

    while ((node = walker.nextNode())) {
      var raw = (node.nodeValue || "").replace(/\s+/g, " ").trim();
      if (!raw) continue;
      var el = node.parentElement;
      if (!el) continue;
      var tag = el.tagName ? el.tagName.toLowerCase() : "";
      if (tag === "script" || tag === "style" || tag === "noscript" || tag === "defs") continue;
      if (tag === "tspan" && el.closest("text")) {
        el = el.closest("text");
      }
      if (seenEls.has(el)) continue;
      seenEls.add(el);

      var passState = _isReadcheckPass(el);
      if (passState === "ignore") continue;

      if (_effectiveOpacity(el, root) <= 0.25) continue;

      var fullText = (el.textContent || "").replace(/\s+/g, " ").trim();
      if (!fullText) continue;

      var rect = el.getBoundingClientRect();
      if (rect.width < 1 || rect.height < 1) continue;

      autoIdx += 1;
      var id = el.id || ("txt_" + autoIdx);
      out.push({
        id: id,
        text: fullText,
        x0: Math.round(rect.left * 10) / 10,
        y0: Math.round(rect.top * 10) / 10,
        x1: Math.round(rect.right * 10) / 10,
        y1: Math.round(rect.bottom * 10) / 10,
        pass: passState === true,
        clipped: _isClipped(el, rect, root),
      });
    }
    return out;
  }

  global.MotionMath = {
    TAU: TAU,
    clamp: clamp,
    lerp: lerp,
    seg: seg,
    smoothstep: smoothstep,
    easeOutCubic: easeOutCubic,
    easeInOutCubic: easeInOutCubic,
    spring: spring,
    mulberry32: mulberry32,
    monotone: monotone,
    track: track,
    worldToScreen: worldToScreen,
    emitEvent: emitEvent,
    collectVisibleTexts: collectVisibleTexts,
  };

  if (typeof global.TEXTS !== "function") {
    global.TEXTS = collectVisibleTexts;
  }
})(window);
