"use client";
import { useRef, useEffect, useCallback } from "react";
import {
  generateBrain, buildPointBuffer, buildLinkIndices,
  N, NUM_PULSES, REG_KEYS,
  GREY, WHITE, HOT, COLD,
  clamp, blend,
  VERT_POINTS, VERT_SPARKS, FRAG_INK,
  type Brain,
} from "../lib/brain-geometry";
import type { TribeData } from "../lib/mock-data";

export interface BrainVizProps {
  tribeData?: TribeData;
  timePosition?: number;      // 0..1
  autoAdvance?: boolean;
  interactive?: boolean;
  className?: string;
}

interface Pulse { a: number; b: number; t: number; life: number; speed: number }

// Compile a WebGL shader program from vertex + fragment source
function compile(gl: WebGLRenderingContext, vert: string, frag: string): WebGLProgram {
  const pr = gl.createProgram()!;
  for (const [type, src] of [[gl.VERTEX_SHADER, vert], [gl.FRAGMENT_SHADER, frag]] as const) {
    const sh = gl.createShader(type)!;
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) console.error(gl.getShaderInfoLog(sh));
    gl.attachShader(pr, sh);
  }
  gl.linkProgram(pr);
  return pr;
}

function at(gl: WebGLRenderingContext, pr: WebGLProgram, name: string) {
  return (pr as any)['_u_' + name] ??= gl.getUniformLocation(pr, name);
}
function set(gl: WebGLRenderingContext, pr: WebGLProgram, name: string, ...v: number[]) {
  (gl as any)['uniform' + v.length + 'f'](at(gl, pr, name), ...v);
}
function feed(gl: WebGLRenderingContext, pr: WebGLProgram, buf: WebGLBuffer, stride: number, skip: number, fields: [string, number][]) {
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  for (const [name, size] of fields) {
    const a = gl.getAttribLocation(pr, name);
    if (a >= 0) { gl.enableVertexAttribArray(a); gl.vertexAttribPointer(a, size, gl.FLOAT, false, stride * 4, skip * 4); }
    skip += size;
  }
}

export default function BrainViz({ tribeData, timePosition, autoAdvance = true, interactive = true, className }: BrainVizProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stateRef = useRef<{
    gl: WebGLRenderingContext;
    brain: Brain;
    dots: WebGLProgram;
    glints: WebGLProgram;
    pointBuf: WebGLBuffer;
    sparkBuf: WebGLBuffer;
    withinBuf: WebGLBuffer; withinLen: number;
    acrossBuf: WebGLBuffer; acrossLen: number;
    pulses: Pulse[];
    heat: number[];
    view: { yaw: number; pitch: number; toYaw: number; toPitch: number };
    grab: [number, number, number, number] | null;
    raf: number;
    born: number;
  } | null>(null);

  // Keep tribe data in a ref so the animation loop always sees the latest
  const tribeRef = useRef(tribeData);
  tribeRef.current = tribeData;
  const timePosRef = useRef(timePosition);
  timePosRef.current = timePosition;
  const autoRef = useRef(autoAdvance);
  autoRef.current = autoAdvance;

  // Init WebGL
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || stateRef.current) return; // idempotent for strict mode

    const glCtx = canvas.getContext("webgl", { alpha: false, antialias: true });
    if (!glCtx) return;
    const gl: WebGLRenderingContext = glCtx;

    const brain = generateBrain();
    const dots = compile(gl, VERT_POINTS, FRAG_INK);
    const glints = compile(gl, VERT_SPARKS, FRAG_INK);

    // Point buffer
    const pointData = buildPointBuffer(brain);
    const pointBuf = gl.createBuffer()!;
    gl.bindBuffer(gl.ARRAY_BUFFER, pointBuf);
    gl.bufferData(gl.ARRAY_BUFFER, pointData, gl.STATIC_DRAW);

    // Link buffers
    const links = buildLinkIndices(brain);
    const withinBuf = gl.createBuffer()!;
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, withinBuf);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, links.within, gl.STATIC_DRAW);
    const acrossBuf = gl.createBuffer()!;
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, acrossBuf);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, links.across, gl.STATIC_DRAW);

    // Spark buffer (dynamic)
    const sparkBuf = gl.createBuffer()!;

    // Blending
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE);

    // Pulses
    const pulses: Pulse[] = Array.from({ length: NUM_PULSES }, () => ({ a: 0, b: 0, t: 1, life: 0, speed: 2 }));

    stateRef.current = {
      gl, brain, dots, glints, pointBuf, sparkBuf,
      withinBuf, withinLen: links.within.length,
      acrossBuf, acrossLen: links.across.length,
      pulses,
      heat: [0, 0, 0, 0],
      view: { yaw: 0, pitch: 0, toYaw: 0, toPitch: 0 },
      grab: null,
      raf: 0,
      born: 0,
    };

    // --- Animation loop ---
    const sparks = new Float32Array(NUM_PULSES * 14);
    let last = 0;

    const level = (r: number) => r < 0 ? .3 : clamp(.5 + .5 * stateRef.current!.heat[r]);

    function hop(pl: Pulse) {
      const S = stateRef.current!;
      let next: number[] = [];
      if (pl.life-- > 0) next = S.brain.near[pl.b].filter(j => j !== pl.a);
      if (next.length) pl.a = pl.b;
      else for (let tries = 0; tries < 12 && !next.length; tries++) {
        const i = Math.floor(Math.random() * N);
        if (Math.random() < .1 + .9 * level(S.brain.regOf[i])) {
          pl.a = i; pl.life = 4 + Math.random() * 8;
          next = S.brain.near[i];
        }
      }
      if (!next.length) { pl.t = 1; return; }
      pl.b = next[Math.floor(Math.random() * next.length)]; pl.t = 0;
    }

    function draw(ms: number) {
      const S = stateRef.current;
      if (!S) return;
      S.raf = requestAnimationFrame(draw);

      const t = ms / 1000, dt = Math.min(.05, t - last); last = t;
      if (!S.born) S.born = t;
      const W = canvas!.clientWidth, H = canvas!.clientHeight;
      if (!W || !H) return;

      // Resize
      const dpr = Math.min(2, devicePixelRatio || 1);
      if (canvas!.width !== Math.round(W * dpr) || canvas!.height !== Math.round(H * dpr)) {
        canvas!.width = Math.round(W * dpr); canvas!.height = Math.round(H * dpr);
      }

      // Compute heat from TRIBE data
      const tribe = tribeRef.current;
      if (tribe) {
        const tLen = tribe.seconds.length;
        // Determine timeline position
        let pos01: number;
        if (timePosRef.current !== undefined) {
          pos01 = timePosRef.current;
        } else if (autoRef.current) {
          const dur = tribe.seconds[tLen - 1] || 20;
          pos01 = ((t - S.born) % (dur * .8)) / (dur * .8); // loop over ~80% of duration speed
        } else {
          pos01 = 0;
        }
        const posIdx = pos01 * (tLen - 1);
        const i0 = Math.min(tLen - 1, Math.floor(posIdx));
        const i1 = Math.min(tLen - 1, i0 + 1);
        const frac = posIdx - i0;

        const peak = Math.max(1, ...tribe.regions.flatMap(r => r.values.map(Math.abs)));
        const warmth = (v: number) => Math.sign(v) * Math.min(1, Math.abs(v) / peak) ** .7;

        for (let ri = 0; ri < 4; ri++) {
          const reg = tribe.regions.find(r => r.name.startsWith(REG_KEYS[ri]));
          if (reg) {
            const v = reg.values[i0] + (reg.values[i1] - reg.values[i0]) * frac;
            S.heat[ri] = warmth(v);
          } else {
            S.heat[ri] = 0;
          }
        }
      }

      // Rotation
      const v = S.view;
      v.yaw += (v.toYaw - v.yaw) * .1;
      v.pitch += (v.toPitch - v.pitch) * .1;
      const yaw = -.55 + Math.sin(t * .3) * .14 + v.yaw;
      const pitch = .16 + v.pitch;
      const rot = [Math.cos(yaw), Math.sin(yaw), Math.cos(pitch), Math.sin(pitch)];

      const scale = Math.min(W, H) * .36;
      const cx = W / 2, cy = H / 2;

      // Tints
      const tint = [GREY, ...S.heat.map(h => blend(GREY, h >= 0 ? HOT : COLD, Math.abs(h)))];
      const lit = S.heat.some(h => Math.abs(h) > .02);
      const litFactor = tribe ? 1 : 0;
      const lights = [1 - .3 * litFactor, ...S.heat.map(h => 1 + (1.15 * Math.abs(h) - .4) * litFactor)];

      // Draw
      gl.viewport(0, 0, canvas!.width, canvas!.height);
      gl.clearColor(20 / 255, 20 / 255, 21 / 255, 1);
      gl.clear(gl.COLOR_BUFFER_BIT);

      const ptSize = dpr * Math.max(.7, scale / 280);

      // Set shared uniforms for both programs
      for (const pr of [S.dots, S.glints]) {
        gl.useProgram(pr);
        set(gl, pr, 'uRes', W, H);
        set(gl, pr, 'uCentre', cx, cy);
        set(gl, pr, 'uRot', rot[0], rot[1], rot[2], rot[3]);
        set(gl, pr, 'uScale', scale);
        set(gl, pr, 'uPoint', ptSize * (pr === S.dots ? 1.7 : 1));
      }

      // Points program
      gl.useProgram(S.dots);
      feed(gl, S.dots, S.pointBuf, 9, 0, [['aBrain', 3], ['aOff', 3], ['aMeta', 3]]);
      set(gl, S.dots, 'uQ', 0); // brain stays assembled
      gl.uniform3fv(at(gl, S.dots, 'uTint'), new Float32Array(tint.flat().map(v => v / 255)));
      gl.uniform1fv(at(gl, S.dots, 'uLight[0]'), new Float32Array(lights));

      // Links
      const wireAlpha = .2;
      set(gl, S.dots, 'uRound', 0);
      set(gl, S.dots, 'uAlpha', wireAlpha);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, S.withinBuf);
      gl.drawElements(gl.LINES, S.withinLen, gl.UNSIGNED_SHORT, 0);
      set(gl, S.dots, 'uAlpha', wireAlpha * .75);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, S.acrossBuf);
      gl.drawElements(gl.LINES, S.acrossLen, gl.UNSIGNED_SHORT, 0);

      // Points
      set(gl, S.dots, 'uRound', 1);
      set(gl, S.dots, 'uAlpha', .9);
      gl.drawArrays(gl.POINTS, 0, N);

      // Signals
      const age = t - S.born;
      if (age > 1) {
        const spark = (r: number) => r >= 0 && Math.abs(S.heat[r]) > .02
          ? blend(WHITE, S.heat[r] > 0 ? HOT : COLD, Math.abs(S.heat[r])).map(x => x / 255)
          : (lit ? WHITE : HOT).map(x => x / 255);

        S.pulses.forEach((pl, n) => {
          if (pl.t >= 1) hop(pl); else pl.t += dt * pl.speed;
          const u = Math.min(1, pl.t), vv = Math.max(0, u - .45);
          const c = spark(S.brain.regOf[pl.a]);
          const pa = S.brain.pts[pl.a], pb = S.brain.pts[pl.b];
          sparks.set([
            pa[0] + (pb[0] - pa[0]) * vv, pa[1] + (pb[1] - pa[1]) * vv, pa[2] + (pb[2] - pa[2]) * vv,
            ...c, 0,
            pa[0] + (pb[0] - pa[0]) * u, pa[1] + (pb[1] - pa[1]) * u, pa[2] + (pb[2] - pa[2]) * u,
            ...c, .9,
          ], n * 14);
        });

        gl.useProgram(S.glints);
        gl.bindBuffer(gl.ARRAY_BUFFER, S.sparkBuf);
        gl.bufferData(gl.ARRAY_BUFFER, sparks, gl.DYNAMIC_DRAW);
        set(gl, S.glints, 'uAlpha', 1);
        feed(gl, S.glints, S.sparkBuf, 7, 0, [['aPos', 3], ['aCol', 4]]);
        set(gl, S.glints, 'uRound', 0);
        gl.drawArrays(gl.LINES, 0, NUM_PULSES * 2);
        // Heads
        feed(gl, S.glints, S.sparkBuf, 14, 7, [['aPos', 3], ['aCol', 4]]);
        set(gl, S.glints, 'uRound', 1);
        gl.drawArrays(gl.POINTS, 0, NUM_PULSES);
      }
    }

    stateRef.current.raf = requestAnimationFrame(draw);

    return () => {
      if (stateRef.current) {
        cancelAnimationFrame(stateRef.current.raf);
        stateRef.current = null;
      }
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Pointer interaction
  const onPointerDown = useCallback((e: React.PointerEvent) => {
    if (!interactive || !stateRef.current) return;
    const v = stateRef.current.view;
    stateRef.current.grab = [e.clientX, e.clientY, v.toYaw, v.toPitch];
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
  }, [interactive]);

  const onPointerMove = useCallback((e: React.PointerEvent) => {
    const S = stateRef.current;
    if (!S?.grab) return;
    S.view.toYaw = S.grab[2] + (e.clientX - S.grab[0]) * .008;
    S.view.toPitch = Math.max(-.9, Math.min(.9, S.grab[3] + (e.clientY - S.grab[1]) * .006));
  }, []);

  const onPointerUp = useCallback(() => {
    if (stateRef.current) stateRef.current.grab = null;
  }, []);

  return (
    <canvas
      ref={canvasRef}
      className={`w-full h-full touch-none ${className ?? ''}`}
      style={{ cursor: interactive ? 'grab' : 'default' }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
    />
  );
}
