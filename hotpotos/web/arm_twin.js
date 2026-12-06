/* HotpotOS 3D Digital Twin Renderer (WebGL2 PiPER-X URDF STL + Perspective Telemetry HUD) */
"use strict";

(() => {
  const URDF_JOINTS = [
    { name: "J1", xyz: [0, 0, 0.123], rpy: [0, 0, Math.PI], limit: [-150, 150] },
    { name: "J2", xyz: [0, 0, 0], rpy: [-Math.PI / 2, -3.005806, -Math.PI], limit: [0, 180] },
    { name: "J3", xyz: [0.28503, 0, 0], rpy: [0, 0, 2.8380798], limit: [-170, 0] },
    { name: "J4", xyz: [0.27364, 0, 0], rpy: [0, 0, 0.0806342], limit: [-89, 89] },
    { name: "J5", xyz: [0.07466, 0, 0], rpy: [-Math.PI / 2, Math.PI / 2, 0], limit: [-89, 89] },
    { name: "J6", xyz: [0, -0.035, 0], rpy: [Math.PI / 2, 0, 0], limit: [-170, 170] },
  ];

  const LINK_COLORS = {
    base_link: [0.20, 0.24, 0.29],
    link1: [0.50, 0.57, 0.67],
    link2: [0.76, 0.81, 0.88],
    link3: [0.54, 0.61, 0.71],
    link4: [0.78, 0.83, 0.89],
    link5: [0.56, 0.63, 0.73],
    link6: [0.80, 0.85, 0.91],
    flange_link: [0.92, 0.37, 0.17],
    gripper_base: [0.16, 0.19, 0.24],
    gripper_link1: [0.68, 0.76, 0.84],
    gripper_link2: [0.68, 0.76, 0.84],
  };

  /* Column-major 4x4 matrix helpers aligned with WebGL uniforms */
  function m4Id() {
    return new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  }

  function m4Mul(a, b) {
    const out = new Float32Array(16);
    for (let col = 0; col < 4; col++) {
      const b0 = b[col * 4], b1 = b[col * 4 + 1], b2 = b[col * 4 + 2], b3 = b[col * 4 + 3];
      for (let row = 0; row < 4; row++) {
        out[col * 4 + row] = a[row] * b0 + a[4 + row] * b1 + a[8 + row] * b2 + a[12 + row] * b3;
      }
    }
    return out;
  }

  function m4Trans(x, y, z) {
    return new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]);
  }

  function m4Rx(a) {
    const c = Math.cos(a), s = Math.sin(a);
    return new Float32Array([1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, 0, 0, 0, 1]);
  }

  function m4Ry(a) {
    const c = Math.cos(a), s = Math.sin(a);
    return new Float32Array([c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 0, 0, 0, 1]);
  }

  function m4Rz(a) {
    const c = Math.cos(a), s = Math.sin(a);
    return new Float32Array([c, s, 0, 0, -s, c, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  }

  function m4Rpy(r, p, y) {
    return m4Mul(m4Rz(y), m4Mul(m4Ry(p), m4Rx(r)));
  }

  function m4Quat(x, y, z, qx, qy, qz, qw) {
    return new Float32Array([
      1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy + qz * qw), 2 * (qx * qz - qy * qw), 0,
      2 * (qx * qy - qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz + qx * qw), 0,
      2 * (qx * qz + qy * qw), 2 * (qy * qz - qx * qw), 1 - 2 * (qx * qx + qy * qy), 0,
      x, y, z, 1,
    ]);
  }

  function m4Pos(m) {
    return [m[12], m[13], m[14]];
  }

  function m4Point(m, v) {
    return [
      m[0] * v[0] + m[4] * v[1] + m[8] * v[2] + m[12],
      m[1] * v[0] + m[5] * v[1] + m[9] * v[2] + m[13],
      m[2] * v[0] + m[6] * v[1] + m[10] * v[2] + m[14],
    ];
  }

  function lookAtZUp(eye, target) {
    const fx = target[0] - eye[0], fy = target[1] - eye[1], fz = target[2] - eye[2];
    const fl = Math.hypot(fx, fy, fz) || 1;
    const f = [fx / fl, fy / fl, fz / fl];
    // right = normalize(f x up(0,0,1)) = [f.y, -f.x, 0]
    let rx = f[1], ry = -f[0], rz = 0;
    const rl = Math.hypot(rx, ry, rz) || 1;
    rx /= rl; ry /= rl;
    // true up = r x f
    const ux = ry * f[2] - rz * f[1];
    const uy = rz * f[0] - rx * f[2];
    const uz = rx * f[1] - ry * f[0];
    return new Float32Array([
      rx, ux, -f[0], 0,
      ry, uy, -f[1], 0,
      rz, uz, -f[2], 0,
      -(rx * eye[0] + ry * eye[1] + rz * eye[2]),
      -(ux * eye[0] + uy * eye[1] + uz * eye[2]),
      (f[0] * eye[0] + f[1] * eye[1] + f[2] * eye[2]),
      1,
    ]);
  }

  function perspective(fovRad, aspect, near, far) {
    const f = 1 / Math.tan(fovRad / 2);
    const nf = 1 / (near - far);
    return new Float32Array([
      f / aspect, 0, 0, 0,
      0, f, 0, 0,
      0, 0, (far + near) * nf, -1,
      0, 0, 2 * far * near * nf, 0,
    ]);
  }

  function computeURDF(jointsDeg, gripperMm) {
    const mats = { base_link: m4Id() };
    const pts = [[0, 0, 0]];
    let T = mats.base_link;
    for (let i = 0; i < URDF_JOINTS.length; i++) {
      const j = URDF_JOINTS[i];
      T = m4Mul(T, m4Trans(j.xyz[0], j.xyz[1], j.xyz[2]));
      T = m4Mul(T, m4Rpy(j.rpy[0], j.rpy[1], j.rpy[2]));
      T = m4Mul(T, m4Rz(((jointsDeg[i] || 0) * Math.PI) / 180));
      mats[`link${i + 1}`] = T;
      pts.push(m4Pos(T));
    }
    mats.flange_link = T;
    const stroke = Math.max(0, Math.min(0.05, (gripperMm ?? 70) / 2000));
    const gripperBase = m4Mul(T, m4Mul(m4Trans(0, 0, 0.0045), m4Rpy(0, 0, Math.PI / 2)));
    mats.gripper_base = gripperBase;
    mats.gripper_link1 = m4Mul(
      gripperBase,
      m4Mul(m4Trans(0, 0, 0.138), m4Mul(m4Rpy(Math.PI / 2, 0, 0), m4Trans(0, 0, stroke))),
    );
    mats.gripper_link2 = m4Mul(
      gripperBase,
      m4Mul(m4Trans(0, 0, 0.138), m4Mul(m4Rpy(Math.PI / 2, 0, -Math.PI), m4Trans(0, 0, stroke))),
    );
    const tcp = m4Mul(T, m4Trans(0, 0, 0.1425));
    const cam = m4Mul(T, m4Quat(-0.00552, -0.08606, 0.03007, 0.007636, 0.002566, 0.019917, 0.999769));
    return {
      mats,
      pts,
      flangePos: m4Pos(T),
      tcpPos: m4Pos(tcp),
      tcpMat: tcp,
      camMat: cam,
      camPos: m4Pos(cam),
      jawLeftStart: m4Point(gripperBase, [0, stroke + 0.005, 0.06]),
      jawLeftTip: m4Point(gripperBase, [0, stroke + 0.005, 0.145]),
      jawRightStart: m4Point(gripperBase, [0, -(stroke + 0.005), 0.06]),
      jawRightTip: m4Point(gripperBase, [0, -(stroke + 0.005), 0.145]),
    };
  }

  function createWebGLStlRenderer(canvas) {
    const gl = canvas.getContext("webgl2", { alpha: true, antialias: true });
    if (!gl) return null;

    const vs = `#version 300 es
      precision highp float;
      layout(location = 0) in vec3 position;
      layout(location = 1) in vec3 normal;
      uniform mat4 viewProj;
      uniform mat4 model;
      uniform vec3 meshScale;
      out vec3 vNormal;
      out vec3 vWorldPos;
      void main() {
        vec4 worldPos = model * vec4(position * meshScale, 1.0);
        gl_Position = viewProj * worldPos;
        vWorldPos = worldPos.xyz;
        vNormal = normalize(mat3(model) * (normal / meshScale));
      }`;

    const fs = `#version 300 es
      precision highp float;
      in vec3 vNormal;
      in vec3 vWorldPos;
      uniform vec3 baseColor;
      uniform float alpha;
      uniform vec3 eyePos;
      out vec4 outColor;
      void main() {
        vec3 N = normalize(vNormal);
        vec3 V = normalize(eyePos - vWorldPos);
        vec3 keyDir = normalize(vec3(0.55, 0.35, 0.85));
        vec3 rimDir = normalize(vec3(-0.75, -0.45, 0.40));
        vec3 H = normalize(keyDir + V);
        float keyDiff = max(dot(N, keyDir), 0.0);
        float rimDiff = max(dot(N, rimDir), 0.0);
        float bounce = max(-N.z, 0.0) * 0.16;
        float spec = pow(max(dot(N, H), 0.0), 30.0) * 0.36;
        float fresnel = pow(1.0 - max(dot(N, V), 0.0), 3.0) * 0.25;
        vec3 lit = baseColor * (0.30 + 0.62 * keyDiff + bounce)
                 + vec3(0.24, 0.58, 0.86) * (0.32 * rimDiff + 0.45 * fresnel)
                 + vec3(1.0, 0.96, 0.90) * spec;
        if (alpha < 0.99) {
          lit = mix(baseColor, vec3(0.32, 0.84, 0.98), 0.55 + fresnel);
        }
        outColor = vec4(lit, alpha);
      }`;

    function compile(type, src) {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    }

    const prog = gl.createProgram();
    gl.attachShader(prog, compile(gl.VERTEX_SHADER, vs));
    gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return null;

    const u = Object.fromEntries(
      ["viewProj", "model", "meshScale", "baseColor", "alpha", "eyePos"].map(k => [
        k, gl.getUniformLocation(prog, k),
      ]),
    );

    const items = [];
    const loadedUrls = new Set();

    async function uploadMesh(spec) {
      const res = await fetch(spec.url);
      if (!res.ok) throw new Error("STL fetch failed");
      const view = new DataView(await res.arrayBuffer());
      const faces = view.getUint32(80, true);
      if (84 + faces * 50 !== view.byteLength) throw new Error("Not binary STL");
      const verts = new Float32Array(faces * 18);
      for (let i = 0; i < faces; i++) {
        const off = 84 + i * 50;
        let nx = view.getFloat32(off, true);
        let ny = view.getFloat32(off + 4, true);
        let nz = view.getFloat32(off + 8, true);
        const v0x = view.getFloat32(off + 12, true), v0y = view.getFloat32(off + 16, true), v0z = view.getFloat32(off + 20, true);
        const v1x = view.getFloat32(off + 24, true), v1y = view.getFloat32(off + 28, true), v1z = view.getFloat32(off + 32, true);
        const v2x = view.getFloat32(off + 36, true), v2y = view.getFloat32(off + 40, true), v2z = view.getFloat32(off + 44, true);
        if (Math.hypot(nx, ny, nz) < 1e-6) {
          const ax = v1x - v0x, ay = v1y - v0y, az = v1z - v0z;
          const bx = v2x - v0x, by = v2y - v0y, bz = v2z - v0z;
          nx = ay * bz - az * by;
          ny = az * bx - ax * bz;
          nz = ax * by - ay * bx;
          const nl = Math.hypot(nx, ny, nz) || 1;
          nx /= nl; ny /= nl; nz /= nl;
        }
        const pts = [[v0x, v0y, v0z], [v1x, v1y, v1z], [v2x, v2y, v2z]];
        for (let j = 0; j < 3; j++) {
          const idx = i * 18 + j * 6;
          verts[idx] = pts[j][0]; verts[idx + 1] = pts[j][1]; verts[idx + 2] = pts[j][2];
          verts[idx + 3] = nx; verts[idx + 4] = ny; verts[idx + 5] = nz;
        }
      }
      const vao = gl.createVertexArray();
      const vbo = gl.createBuffer();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.bufferData(gl.ARRAY_BUFFER, verts, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 24, 0);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, 12);
      const origin = m4Mul(
        m4Trans(...(spec.xyz || [0, 0, 0])),
        m4Rpy(...(spec.rpy || [0, 0, 0])),
      );
      items.push({ spec, vao, count: faces * 3, origin, scale: spec.scale || [1, 1, 1] });
    }

    return {
      load(meshes) {
        if (!Array.isArray(meshes)) return;
        for (const m of meshes) {
          if (!m?.url || loadedUrls.has(m.url)) continue;
          loadedUrls.add(m.url);
          uploadMesh(m).catch(() => {});
        }
      },
      count: () => items.length,
      draw(viewProj, eyePos, mats, ghostMats, gripping, width, height, dpr) {
        const bw = Math.max(1, Math.floor(width * dpr));
        const bh = Math.max(1, Math.floor(height * dpr));
        if (canvas.width !== bw || canvas.height !== bh) {
          canvas.width = bw;
          canvas.height = bh;
        }
        gl.viewport(0, 0, bw, bh);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        if (!items.length) return 0;

        gl.enable(gl.DEPTH_TEST);
        gl.useProgram(prog);
        gl.uniformMatrix4fv(u.viewProj, false, viewProj);
        gl.uniform3fv(u.eyePos, eyePos);

        // Solid live URDF robot
        gl.disable(gl.BLEND);
        gl.depthMask(true);
        gl.uniform1f(u.alpha, 1.0);
        for (const item of items) {
          const linkMat = mats[item.spec.link];
          if (!linkMat) continue;
          const color =
            gripping && item.spec.link.startsWith("gripper_link")
              ? [0.97, 0.45, 0.22]
              : (LINK_COLORS[item.spec.link] || [0.65, 0.72, 0.80]);
          gl.uniformMatrix4fv(u.model, false, m4Mul(linkMat, item.origin));
          gl.uniform3fv(u.meshScale, item.scale);
          gl.uniform3fv(u.baseColor, color);
          gl.bindVertexArray(item.vao);
          gl.drawArrays(gl.TRIANGLES, 0, item.count);
        }

        // Translucent target ghost pose
        if (ghostMats) {
          gl.enable(gl.BLEND);
          gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
          gl.depthMask(false);
          gl.uniform1f(u.alpha, 0.20);
          for (const item of items) {
            if (item.spec.link === "base_link") continue;
            const linkMat = ghostMats[item.spec.link];
            if (!linkMat) continue;
            gl.uniformMatrix4fv(u.model, false, m4Mul(linkMat, item.origin));
            gl.uniform3fv(u.meshScale, item.scale);
            gl.uniform3fv(u.baseColor, [0.28, 0.84, 0.98]);
            gl.bindVertexArray(item.vao);
            gl.drawArrays(gl.TRIANGLES, 0, item.count);
          }
          gl.depthMask(true);
          gl.disable(gl.BLEND);
        }
        return items.length;
      },
    };
  }

  window.createArmDigitalTwin = function (options) {
    const glCanvas = options.glCanvas;
    const hudCanvas = options.hudCanvas;
    const ctx = hudCanvas.getContext("2d");
    const isLocalHost = ["127.0.0.1", "localhost"].includes(window.location.hostname);
    const isArmLinux = /aarch64|armv[678]|linux.*arm/i.test(`${navigator.userAgent} ${navigator.platform || ""}`);
    const glParam = new URLSearchParams(window.location.search).get("gl");
    const disableWebGL = glParam === "0" || ((isLocalHost || isArmLinux) && glParam !== "1");
    const glRenderer = disableWebGL ? null : createWebGLStlRenderer(glCanvas);

    let yaw = -0.82;
    let pitch = 0.56;
    let dist = 0.84;
    const camTarget = [0.10, -0.10, 0.12];

    let targetJoints = [-49.8, 5.4, -30.5, 65.2, 6.2, -30.0];
    let displayJoints = [...targetJoints];
    let targetGripper = 74.0;
    let displayGripper = 74.0;

    let telemetry = null;
    let taskState = { status: "idle", fsm: null, stage: null, sub_stage: null };
    let menuLookup = new Map();
    const rememberedTags = new Map();
    const tcpTrail = [];
    let lastTrailAt = 0;

    let drag = null;
    let pinchDist = null;

    function projectPoint(vp, p, w, h) {
      const cw = vp[3] * p[0] + vp[7] * p[1] + vp[11] * p[2] + vp[15];
      if (cw <= 0.05) return null;
      const cx = vp[0] * p[0] + vp[4] * p[1] + vp[8] * p[2] + vp[12];
      const cy = vp[1] * p[0] + vp[5] * p[1] + vp[9] * p[2] + vp[13];
      return [(cx / cw * 0.5 + 0.5) * w, (0.5 - cy / cw * 0.5) * h, cw];
    }

    function pickGhostJoints() {
      const cfg = telemetry?.hotpotos_config || {};
      const active = ["submitted", "unconfirmed", "accepted", "running"].includes(taskState?.status);
      if (!active) return null;
      if (taskState.sub_stage === "look_at_pot" && Array.isArray(cfg.pot_view_joints_deg)) return cfg.pot_view_joints_deg;
      if (taskState.sub_stage === "look_at_food" && Array.isArray(cfg.food_view_joints_deg)) return cfg.food_view_joints_deg;
      if (taskState.sub_stage === "retrieve_view_1" && Array.isArray(cfg.retrieve_view_1_joints_deg)) return cfg.retrieve_view_1_joints_deg;
      if (taskState.sub_stage === "retrieve_view_2" && Array.isArray(cfg.retrieve_view_2_joints_deg)) return cfg.retrieve_view_2_joints_deg;
      if (taskState.stage === "MOVE_TO_SERVE" && Array.isArray(cfg.serve_pose_joints_deg)) return cfg.serve_pose_joints_deg;
      return null;
    }

    function drawProceduralArm(vp, fk, ghostFk, gripping, w, h) {
      const proj = p => projectPoint(vp, p, w, h);
      if (ghostFk) {
        ctx.save();
        ctx.setLineDash([4, 4]);
        ctx.strokeStyle = "rgba(64, 214, 255, 0.38)";
        ctx.lineWidth = 3;
        ctx.beginPath();
        ghostFk.pts.forEach((p, idx) => {
          const sp = proj(p);
          if (!sp) return;
          if (idx === 0) ctx.moveTo(sp[0], sp[1]);
          else ctx.lineTo(sp[0], sp[1]);
        });
        ctx.stroke();
        ctx.restore();
      }
      // Base cylinder pedestal
      const b0 = proj([0, 0, 0]);
      const b1 = proj([0, 0, 0.03]);
      if (b0 && b1) {
        ctx.fillStyle = "#262d38";
        ctx.strokeStyle = "#485669";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.ellipse(b0[0], b0[1], 18, 9, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      }
      for (let i = 0; i < fk.pts.length - 1; i++) {
        const pa = proj(fk.pts[i]);
        const pb = proj(fk.pts[i + 1]);
        if (!pa || !pb) continue;
        const linkW = Math.max(4, 12 - i * 1.1);
        ctx.strokeStyle = "#161b24";
        ctx.lineWidth = linkW + 3;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(pa[0], pa[1]);
        ctx.lineTo(pb[0], pb[1]);
        ctx.stroke();

        ctx.strokeStyle = i % 2 === 0 ? "#8295ab" : "#c7d3e0";
        ctx.lineWidth = linkW;
        ctx.beginPath();
        ctx.moveTo(pa[0], pa[1]);
        ctx.lineTo(pb[0], pb[1]);
        ctx.stroke();
      }
      // Flange collar + parallel gripper fingers
      const fp = proj(fk.flangePos);
      const tp = proj(fk.tcpPos);
      if (fp && tp) {
        ctx.strokeStyle = "#e8602c";
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.moveTo(fp[0], fp[1]);
        ctx.lineTo(tp[0], tp[1]);
        ctx.stroke();
      }
      const jawColor = gripping ? "#ff7340" : "#89d6eb";
      for (const [s, e] of [[fk.jawLeftStart, fk.jawLeftTip], [fk.jawRightStart, fk.jawRightTip]]) {
        const ps = proj(s), pe = proj(e);
        if (ps && pe) {
          ctx.strokeStyle = jawColor;
          ctx.lineWidth = 3;
          ctx.beginPath();
          ctx.moveTo(ps[0], ps[1]);
          ctx.lineTo(pe[0], pe[1]);
          ctx.stroke();
        }
      }
      for (let i = 1; i < fk.pts.length; i++) {
        const jp = proj(fk.pts[i]);
        if (!jp) continue;
        ctx.fillStyle = "#ff7847";
        ctx.beginPath();
        ctx.arc(jp[0], jp[1], 3.8, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    function drawHudOverlay(vp, fk, ghostFk, meshCount, gripping, w, h, nowMs) {
      ctx.clearRect(0, 0, w, h);
      const proj = p => projectPoint(vp, p, w, h);

      // 1. Perspective workspace grid & reach ring
      for (let v = -400; v <= 400; v += 100) {
        const m = v / 1000;
        const main = v === 0;
        ctx.strokeStyle = main ? "rgba(120, 146, 178, 0.25)" : "rgba(110, 130, 155, 0.12)";
        ctx.lineWidth = main ? 1.2 : 1;
        const a1 = proj([-0.4, m, 0]), b1 = proj([0.4, m, 0]);
        if (a1 && b1) {
          ctx.beginPath(); ctx.moveTo(a1[0], a1[1]); ctx.lineTo(b1[0], b1[1]); ctx.stroke();
        }
        const a2 = proj([m, -0.4, 0]), b2 = proj([m, 0.4, 0]);
        if (a2 && b2) {
          ctx.beginPath(); ctx.moveTo(a2[0], a2[1]); ctx.lineTo(b2[0], b2[1]); ctx.stroke();
        }
      }
      for (const [radius, col] of [[0.45, "rgba(255, 118, 66, 0.22)"], [0.13, "rgba(110, 140, 170, 0.16)"]]) {
        ctx.save();
        ctx.setLineDash([5, 5]);
        ctx.strokeStyle = col;
        ctx.lineWidth = 1.1;
        ctx.beginPath();
        let started = false;
        for (let i = 0; i <= 48; i++) {
          const ang = (i / 48) * Math.PI * 2;
          const sp = proj([radius * Math.cos(ang), radius * Math.sin(ang), 0]);
          if (!sp) continue;
          if (!started) { ctx.moveTo(sp[0], sp[1]); started = true; }
          else ctx.lineTo(sp[0], sp[1]);
        }
        ctx.stroke();
        ctx.restore();
      }

      // Base XYZ axes
      for (const [pt, col, lbl] of [
        [[0.12, 0, 0], "#f87171", "X"],
        [[0, 0.12, 0], "#34d399", "Y"],
        [[0, 0, 0.12], "#60a5fa", "Z"],
      ]) {
        const p0 = proj([0, 0, 0]), p1 = proj(pt);
        if (p0 && p1) {
          ctx.strokeStyle = col;
          ctx.lineWidth = 1.6;
          ctx.beginPath(); ctx.moveTo(p0[0], p0[1]); ctx.lineTo(p1[0], p1[1]); ctx.stroke();
          ctx.fillStyle = col;
          ctx.font = "600 10px ui-monospace, monospace";
          ctx.fillText(lbl, p1[0] + 4, p1[1] - 3);
        }
      }

      // 2. Fallback procedural links if STL meshes unavailable
      if (!meshCount) {
        drawProceduralArm(vp, fk, ghostFk, gripping, w, h);
      }

      // 3. Hotpot Arena hologram anchored near Pot Tag (or last seen Pot Tag)
      const potId = telemetry?.pot_tag_id ?? 2;
      const potEntry = rememberedTags.get(potId);
      const potCenterM = potEntry
        ? [potEntry.base_mm[0] / 1000, potEntry.base_mm[1] / 1000, Math.max(0.01, potEntry.base_mm[2] / 1000 - 0.04)]
        : [0.14, -0.27, 0.04];

      ctx.save();
      ctx.strokeStyle = potEntry ? "rgba(255, 108, 52, 0.55)" : "rgba(255, 108, 52, 0.25)";
      ctx.fillStyle = "rgba(255, 92, 36, 0.06)";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      let potStarted = false;
      for (let i = 0; i <= 40; i++) {
        const ang = (i / 40) * Math.PI * 2;
        const sp = proj([potCenterM[0] + 0.115 * Math.cos(ang), potCenterM[1] + 0.115 * Math.sin(ang), potCenterM[2]]);
        if (!sp) continue;
        if (!potStarted) { ctx.moveTo(sp[0], sp[1]); potStarted = true; }
        else ctx.lineTo(sp[0], sp[1]);
      }
      ctx.closePath();
      ctx.fill();
      ctx.stroke();

      // Divider across pot (left / right hotpot slot indicator)
      const divA = proj([potCenterM[0], potCenterM[1] - 0.11, potCenterM[2]]);
      const divB = proj([potCenterM[0], potCenterM[1] + 0.11, potCenterM[2]]);
      if (divA && divB) {
        ctx.strokeStyle = "rgba(255, 146, 98, 0.38)";
        ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.moveTo(divA[0], divA[1]); ctx.lineTo(divB[0], divB[1]); ctx.stroke();
      }
      const potLbl = proj([potCenterM[0], potCenterM[1], potCenterM[2]]);
      if (potLbl) {
        ctx.fillStyle = "rgba(255, 176, 134, 0.78)";
        ctx.font = "700 10px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("🍲 火锅煮区", potLbl[0], potLbl[1] + 4);
        ctx.textAlign = "left";
      }
      const occ = telemetry?.pot_slots_occupied || {};
      const slotHints = [
        ["left", [potCenterM[0] + 0.055, potCenterM[1] + 0.015, potCenterM[2] + 0.01]],
        ["right", [potCenterM[0] - 0.055, potCenterM[1] - 0.015, potCenterM[2] + 0.01]],
      ];
      for (const [slotId, sp3] of slotHints) {
        const spt = proj(sp3);
        if (!spt) continue;
        const occTag = occ[slotId];
        const dishName = occTag !== undefined ? (menuLookup.get(Number(occTag))?.name || `Tag ${occTag}`) : "";
        ctx.strokeStyle = occTag !== undefined ? "rgba(52, 211, 153, 0.85)" : "rgba(255, 160, 110, 0.25)";
        ctx.fillStyle = occTag !== undefined ? "rgba(52, 211, 153, 0.22)" : "rgba(255, 160, 110, 0.05)";
        ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.arc(spt[0], spt[1], occTag !== undefined ? 6 : 4, 0, Math.PI * 2);
        ctx.fill(); ctx.stroke();
        if (dishName) {
          ctx.fillStyle = "#86efac";
          ctx.font = "700 9.5px system-ui, sans-serif";
          ctx.textAlign = "center";
          ctx.fillText(dishName, spt[0], spt[1] - 9);
          ctx.textAlign = "left";
        }
      }
      ctx.restore();

      // 4. Eye-in-hand camera housing + FOV scan frustum
      const camOrigin = fk.camPos;
      const camScreen = proj(camOrigin);
      const isDetect = taskState?.stage === "DETECT" && ["running", "accepted"].includes(taskState?.status);
      const pulse = 0.5 + 0.5 * Math.sin(nowMs * 0.006);
      if (camScreen) {
        // Draw FOV rays forward along camera optical +Z (22cm)
        const d = isDetect ? 0.25 : 0.14;
        const dx = 0.085, dy = 0.065;
        const corners = [
          m4Point(fk.camMat, [-dx, -dy, d]),
          m4Point(fk.camMat, [dx, -dy, d]),
          m4Point(fk.camMat, [dx, dy, d]),
          m4Point(fk.camMat, [-dx, dy, d]),
        ].map(proj);
        ctx.save();
        ctx.strokeStyle = isDetect
          ? `rgba(56, 224, 196, ${0.32 + 0.35 * pulse})`
          : "rgba(96, 180, 240, 0.16)";
        ctx.lineWidth = isDetect ? 1.3 : 0.9;
        for (const c of corners) {
          if (!c) continue;
          ctx.beginPath(); ctx.moveTo(camScreen[0], camScreen[1]); ctx.lineTo(c[0], c[1]); ctx.stroke();
        }
        if (corners.every(Boolean)) {
          ctx.fillStyle = isDetect ? "rgba(56, 224, 196, 0.06)" : "rgba(96, 180, 240, 0.025)";
          ctx.beginPath();
          ctx.moveTo(corners[0][0], corners[0][1]);
          for (let i = 1; i < 4; i++) ctx.lineTo(corners[i][0], corners[i][1]);
          ctx.closePath();
          ctx.fill();
          ctx.stroke();
        }
        ctx.fillStyle = "#38e0c4";
        ctx.beginPath();
        ctx.arc(camScreen[0], camScreen[1], 3.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }

      // 5. Detected & remembered AprilTags (current recognition targets!)
      let activeTargetPos = null;
      const activeFoodId = taskState?.food_tag_id;
      for (const [tagId, entry] of rememberedTags.entries()) {
        if (!Array.isArray(entry.base_mm)) continue;
        const p3 = [entry.base_mm[0] / 1000, entry.base_mm[1] / 1000, entry.base_mm[2] / 1000];
        if (tagId === activeFoodId || (taskState?.sub_stage === "look_at_pot" && entry.role === "pot")) {
          activeTargetPos = p3;
        }
        const sp = proj(p3);
        const floor = proj([p3[0], p3[1], 0]);
        if (!sp) continue;

        const live = entry.live;
        const isPot = entry.role === "pot";
        const baseRgb = isPot ? "255, 118, 62" : (live ? "52, 211, 153" : "148, 163, 184");

        // Drop plumb line to Z=0 table plane
        if (floor) {
          ctx.save();
          ctx.setLineDash([3, 3]);
          ctx.strokeStyle = `rgba(${baseRgb}, ${live ? 0.45 : 0.22})`;
          ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(sp[0], sp[1]); ctx.lineTo(floor[0], floor[1]); ctx.stroke();
          ctx.fillStyle = `rgba(${baseRgb}, ${live ? 0.55 : 0.25})`;
          ctx.beginPath(); ctx.ellipse(floor[0], floor[1], 6, 3, 0, 0, Math.PI * 2); ctx.fill();
          ctx.restore();
        }

        // Laser lock line from camera lens when live
        if (live && camScreen) {
          ctx.save();
          ctx.setLineDash([4, 4]);
          ctx.strokeStyle = `rgba(${baseRgb}, 0.35)`;
          ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(camScreen[0], camScreen[1]); ctx.lineTo(sp[0], sp[1]); ctx.stroke();
          ctx.restore();
        }

        // Expanding radar pulse ring for live detected tag
        if (live) {
          const ringR = 8 + 10 * ((nowMs % 1500) / 1500);
          const ringA = 0.65 * (1 - (nowMs % 1500) / 1500);
          ctx.strokeStyle = `rgba(${baseRgb}, ${ringA.toFixed(2)})`;
          ctx.lineWidth = 1.5;
          ctx.beginPath(); ctx.arc(sp[0], sp[1], ringR, 0, Math.PI * 2); ctx.stroke();
        }

        // Diamond reticle
        ctx.save();
        ctx.translate(sp[0], sp[1]);
        ctx.fillStyle = `rgba(${baseRgb}, ${live ? 0.95 : 0.45})`;
        ctx.strokeStyle = "#0b0e14";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(0, -6); ctx.lineTo(6, 0); ctx.lineTo(0, 6); ctx.lineTo(-6, 0); ctx.closePath();
        ctx.fill();
        ctx.stroke();

        // Compact floating telemetry pill
        const label = `${entry.name} (#${tagId})`;
        const coord = `${Math.round(entry.base_mm[0])}, ${Math.round(entry.base_mm[1])}, ${Math.round(entry.base_mm[2])}`;
        ctx.font = "700 10.5px system-ui, sans-serif";
        const tw = Math.max(ctx.measureText(label).width, ctx.measureText(coord).width) + 12;
        const bx = 9, by = -20;
        ctx.fillStyle = live ? "rgba(14, 19, 27, 0.86)" : "rgba(14, 19, 27, 0.60)";
        ctx.strokeStyle = `rgba(${baseRgb}, ${live ? 0.72 : 0.35})`;
        ctx.lineWidth = 1;
        ctx.beginPath();
        if (typeof ctx.roundRect === "function") {
          ctx.roundRect(bx, by, tw, 27, 5);
        } else {
          ctx.rect(bx, by, tw, 27);
        }
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = live ? "#f8fafc" : "#cbd5e1";
        ctx.fillText(label, bx + 6, by + 11);
        ctx.font = "500 9.5px ui-monospace, monospace";
        ctx.fillStyle = `rgb(${baseRgb})`;
        ctx.fillText(coord, bx + 6, by + 22);
        ctx.restore();
      }

      // 6. TCP motion breadcrumb trail
      if (tcpTrail.length > 1) {
        ctx.save();
        for (let i = 1; i < tcpTrail.length; i++) {
          const p0 = proj(tcpTrail[i - 1]);
          const p1 = proj(tcpTrail[i]);
          if (!p0 || !p1) continue;
          const fade = i / tcpTrail.length;
          ctx.strokeStyle = `rgba(255, 114, 58, ${(fade * 0.78).toFixed(2)})`;
          ctx.lineWidth = 1.2 + fade * 1.6;
          ctx.beginPath(); ctx.moveTo(p0[0], p0[1]); ctx.lineTo(p1[0], p1[1]); ctx.stroke();
        }
        ctx.restore();
      }

      // 7. Active trajectory guide vector TCP -> target
      const tcpScreen = proj(fk.tcpPos);
      if (activeTargetPos && tcpScreen && ["MOVE_TO_FOOD", "MOVE_TO_POT", "MOVE_TO_POT_FOOD"].includes(taskState?.stage)) {
        const tgtScreen = proj(activeTargetPos);
        if (tgtScreen) {
          ctx.save();
          ctx.setLineDash([6, 4]);
          ctx.lineDashOffset = -(nowMs * 0.025);
          ctx.strokeStyle = "rgba(255, 165, 86, 0.85)";
          ctx.lineWidth = 1.8;
          ctx.beginPath(); ctx.moveTo(tcpScreen[0], tcpScreen[1]); ctx.lineTo(tgtScreen[0], tgtScreen[1]); ctx.stroke();
          ctx.restore();
        }
      }

      // 8. TCP end-effector glow dot
      if (tcpScreen) {
        ctx.save();
        ctx.fillStyle = gripping ? "#ff7a42" : "#67e8f9";
        ctx.shadowColor = gripping ? "#ff7a42" : "#67e8f9";
        ctx.shadowBlur = 10;
        ctx.beginPath(); ctx.arc(tcpScreen[0], tcpScreen[1], 4.2, 0, Math.PI * 2); ctx.fill();
        ctx.restore();
      }
    }

    function drawLiteArm(vp, fk, gripping, w, h) {
      ctx.clearRect(0, 0, w, h);
      const proj = pt => projectPoint(pt, vp, w, h);

      // Minimal floor crosshair
      ctx.strokeStyle = "rgba(148, 163, 184, 0.22)";
      ctx.lineWidth = 1;
      for (const v of [-0.3, 0, 0.3]) {
        const a = proj([v, -0.35, 0]), b = proj([v, 0.35, 0]);
        if (a && b) { ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke(); }
        const c = proj([-0.35, v, 0]), d = proj([0.35, v, 0]);
        if (c && d) { ctx.beginPath(); ctx.moveTo(c[0], c[1]); ctx.lineTo(d[0], d[1]); ctx.stroke(); }
      }

      // Simple 6-link capsule arm (zero shadows/gradients for instant CPU rendering)
      const pts = fk.pts.map(proj);
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      const widths = [11, 9, 8, 7, 6, 5];
      for (let i = 0; i < pts.length - 1; i++) {
        const a = pts[i], b = pts[i + 1];
        if (!a || !b) continue;
        ctx.strokeStyle = i % 2 === 0 ? "#cbd5e1" : "#64748b";
        ctx.lineWidth = widths[Math.min(i, widths.length - 1)];
        ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
      }
      for (let i = 0; i < pts.length; i++) {
        const p = pts[i];
        if (!p) continue;
        ctx.fillStyle = i === 0 ? "#475569" : "#ea580c";
        ctx.beginPath(); ctx.arc(p[0], p[1], i === 0 ? 6 : 4.2, 0, Math.PI * 2); ctx.fill();
      }

      // Simple 2-finger gripper + TCP dot
      const ls = proj(fk.jawLeftStart);
      const lt = proj(fk.jawLeftTip);
      const rs = proj(fk.jawRightStart);
      const rt = proj(fk.jawRightTip);
      const tcp = proj(fk.tcpPos);
      ctx.strokeStyle = gripping ? "#ea580c" : "#0284c7";
      ctx.lineWidth = 3.5;
      if (ls && lt) { ctx.beginPath(); ctx.moveTo(ls[0], ls[1]); ctx.lineTo(lt[0], lt[1]); ctx.stroke(); }
      if (rs && rt) { ctx.beginPath(); ctx.moveTo(rs[0], rs[1]); ctx.lineTo(rt[0], rt[1]); ctx.stroke(); }
      if (ls && rs) { ctx.beginPath(); ctx.moveTo(ls[0], ls[1]); ctx.lineTo(rs[0], rs[1]); ctx.stroke(); }
      if (tcp) {
        ctx.fillStyle = gripping ? "#ea580c" : "#0284c7";
        ctx.beginPath(); ctx.arc(tcp[0], tcp[1], 4.5, 0, Math.PI * 2); ctx.fill();
      }
    }

    let lastDrawAt = 0;
    let lastLiteKey = "";
    function loop(nowMs) {
      const minInterval = glRenderer ? (drag ? 50 : 100) : (drag ? 33 : 66);
      if (nowMs - lastDrawAt < minInterval) {
        window.requestAnimationFrame(loop);
        return;
      }
      lastDrawAt = nowMs;
      const alpha = glRenderer ? 0.24 : 0.65;
      for (let i = 0; i < 6; i++) {
        const diff = targetJoints[i] - displayJoints[i];
        displayJoints[i] = Math.abs(diff) < 0.05 ? targetJoints[i] : displayJoints[i] + diff * alpha;
      }
      const gDiff = targetGripper - displayGripper;
      displayGripper = Math.abs(gDiff) < 0.2 ? targetGripper : displayGripper + gDiff * alpha;

      const w = hudCanvas.clientWidth;
      const h = hudCanvas.clientHeight;
      if (w > 0 && h > 0) {
        const dpr = 1;
        const bw = Math.floor(w * dpr);
        const bh = Math.floor(h * dpr);

        if (!glRenderer) {
          const liteKey = `${bw}x${bh}|${yaw.toFixed(2)},${pitch.toFixed(2)},${dist.toFixed(2)}|${displayJoints.map(v => v.toFixed(1)).join(",")}|${displayGripper.toFixed(0)}`;
          if (liteKey === lastLiteKey) {
            window.requestAnimationFrame(loop);
            return;
          }
          lastLiteKey = liteKey;
          if (hudCanvas.width !== bw || hudCanvas.height !== bh) {
            hudCanvas.width = bw;
            hudCanvas.height = bh;
          }
          ctx.setTransform(1, 0, 0, 1, 0, 0);
          const eye = [
            camTarget[0] + dist * Math.cos(pitch) * Math.cos(yaw),
            camTarget[1] + dist * Math.cos(pitch) * Math.sin(yaw),
            camTarget[2] + dist * Math.sin(pitch),
          ];
          const vp = m4Mul(perspective((40 * Math.PI) / 180, w / h, 0.04, 6.0), lookAtZUp(eye, camTarget));
          const fk = computeURDF(displayJoints, displayGripper);
          drawLiteArm(vp, fk, displayGripper < 35, w, h);
          window.requestAnimationFrame(loop);
          return;
        }

        if (hudCanvas.width !== bw || hudCanvas.height !== bh) {
          hudCanvas.width = bw;
          hudCanvas.height = bh;
        }
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

        const eye = [
          camTarget[0] + dist * Math.cos(pitch) * Math.cos(yaw),
          camTarget[1] + dist * Math.cos(pitch) * Math.sin(yaw),
          camTarget[2] + dist * Math.sin(pitch),
        ];
        const vp = m4Mul(perspective((40 * Math.PI) / 180, w / h, 0.04, 6.0), lookAtZUp(eye, camTarget));
        const fk = computeURDF(displayJoints, displayGripper);
        const ghostJoints = pickGhostJoints();
        const ghostFk = ghostJoints ? computeURDF(ghostJoints, 75) : null;
        const gripping = displayGripper < 35;

        if (nowMs - lastTrailAt > 90) {
          lastTrailAt = nowMs;
          const prev = tcpTrail[tcpTrail.length - 1];
          const p = fk.tcpPos;
          if (!prev || Math.hypot(p[0] - prev[0], p[1] - prev[1], p[2] - prev[2]) > 0.003) {
            tcpTrail.push(p);
            if (tcpTrail.length > 42) tcpTrail.shift();
          }
        }

        const meshCount = glRenderer
          ? glRenderer.draw(vp, eye, fk.mats, ghostFk ? ghostFk.mats : null, gripping, w, h, dpr)
          : 0;
        drawHudOverlay(vp, fk, ghostFk, meshCount, gripping, w, h, nowMs);
      }
      window.requestAnimationFrame(loop);
    }

    /* Pointer & touch orbit + pinch zoom */
    hudCanvas.addEventListener("pointerdown", e => {
      if (e.button && e.button !== 0) return;
      drag = { x: e.clientX, y: e.clientY, id: e.pointerId };
      try { hudCanvas.setPointerCapture(e.pointerId); } catch {}
    });
    hudCanvas.addEventListener("pointermove", e => {
      if (!drag || e.pointerId !== drag.id) return;
      yaw -= (e.clientX - drag.x) * 0.011;
      pitch = Math.max(0.08, Math.min(1.53, pitch + (e.clientY - drag.y) * 0.011));
      drag.x = e.clientX;
      drag.y = e.clientY;
    });
    hudCanvas.addEventListener("pointerup", () => { drag = null; });
    hudCanvas.addEventListener("pointercancel", () => { drag = null; });
    hudCanvas.addEventListener("wheel", e => {
      e.preventDefault();
      dist = Math.max(0.42, Math.min(1.75, dist * Math.exp(e.deltaY * 0.001)));
    }, { passive: false });
    hudCanvas.addEventListener("touchstart", e => {
      if (e.touches.length === 2) {
        drag = null;
        pinchDist = Math.hypot(
          e.touches[0].clientX - e.touches[1].clientX,
          e.touches[0].clientY - e.touches[1].clientY,
        );
      }
    }, { passive: true });
    hudCanvas.addEventListener("touchmove", e => {
      if (e.touches.length === 2 && pinchDist) {
        const next = Math.hypot(
          e.touches[0].clientX - e.touches[1].clientX,
          e.touches[0].clientY - e.touches[1].clientY,
        );
        if (next > 0) dist = Math.max(0.42, Math.min(1.75, dist * (pinchDist / next)));
        pinchDist = next;
      }
    }, { passive: true });
    hudCanvas.addEventListener("dblclick", () => {
      yaw = -0.82; pitch = 0.56; dist = 0.84;
    });

    window.requestAnimationFrame(loop);

    return {
      limitsDeg: URDF_JOINTS.map(j => j.limit),
      setPreset(name) {
        if (name === "top") { yaw = -Math.PI / 2; pitch = 1.52; dist = 0.88; }
        else if (name === "side") { yaw = 0.0; pitch = 0.24; dist = 0.88; }
        else { yaw = -0.82; pitch = 0.56; dist = 0.84; }
      },
      setTaskState(state) {
        taskState = state || { status: "idle" };
      },
      setMenu(menu) {
        menuLookup = menu;
      },
      updateTelemetry(nextTelemetry) {
        telemetry = nextTelemetry;
        if (glRenderer && nextTelemetry?.meshes) glRenderer.load(nextTelemetry.meshes);
        if (Array.isArray(nextTelemetry?.arm?.joints_deg) && nextTelemetry.arm.joints_deg.length >= 6) {
          targetJoints = nextTelemetry.arm.joints_deg.slice(0, 6);
        }
        if (typeof nextTelemetry?.arm?.gripper_mm === "number") {
          targetGripper = nextTelemetry.arm.gripper_mm;
        }
        const now = Date.now();
        for (const entry of rememberedTags.values()) {
          entry.live = false;
        }
        for (const det of nextTelemetry?.detections || []) {
          const id = det.id;
          const menuItem = menuLookup.get(id);
          rememberedTags.set(id, {
            id,
            role: det.role || (id === nextTelemetry.pot_tag_id ? "pot" : "food"),
            name: det.name || (menuItem ? menuItem.name : `Tag ${id}`),
            base_mm: det.base_mm,
            cam_mm: det.cam_mm,
            live: true,
            seenAt: now,
          });
        }
        // Expire non-pot stale tags after 45s
        for (const [id, entry] of rememberedTags.entries()) {
          if (!entry.live && entry.role !== "pot" && now - entry.seenAt > 45000) {
            rememberedTags.delete(id);
          }
        }
      },
      getStats() {
        const fk = computeURDF(displayJoints, displayGripper);
        return {
          meshCount: glRenderer ? glRenderer.count() : 0,
          jointsDeg: displayJoints,
          gripperMm: displayGripper,
          tcpMm: fk.tcpPos.map(v => Math.round(v * 1000)),
          liveTags: Array.from(rememberedTags.values()).filter(t => t.live),
          rememberedTags: Array.from(rememberedTags.values()),
        };
      },
    };
  };
})();
