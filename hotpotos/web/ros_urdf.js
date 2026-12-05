window.createUrdfView = function (canvas) {
  const gl = canvas.getContext('webgl2', {alpha:true, antialias:true});
  if (!gl) return null;
  const vertex = `#version 300 es
    precision highp float;
    layout(location=0) in vec3 position;
    layout(location=1) in vec3 normal;
    uniform mat4 model;
    uniform vec3 meshScale;
    uniform vec4 view;
    uniform vec2 pixels;
    out vec3 worldNormal;
    void main() {
      vec3 p = (model * vec4(position * meshScale, 1.0)).xyz * 1000.0;
      float side = p.x * view.x - p.y * view.y;
      float forward = p.x * view.y + p.y * view.x;
      gl_Position = vec4(side * pixels.x, -0.34 + (p.z * view.w - forward * view.z) * pixels.y,
                         (forward * view.w - p.z * view.z) / 1500.0, 1.0);
      worldNormal = normalize(mat3(model) * (normal / meshScale));
    }`;
  const fragment = `#version 300 es
    precision highp float;
    in vec3 worldNormal;
    uniform vec3 baseColor;
    out vec4 color;
    void main() {
      float light = max(dot(normalize(worldNormal), normalize(vec3(0.45, -0.25, 0.9))), 0.0);
      color = vec4(baseColor * (0.52 + 0.48 * light), 1.0);
    }`;
  function shader(type, source) {
    const item = gl.createShader(type);
    gl.shaderSource(item, source);
    gl.compileShader(item);
    if (!gl.getShaderParameter(item, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(item));
    return item;
  }
  const program = gl.createProgram();
  gl.attachShader(program, shader(gl.VERTEX_SHADER, vertex));
  gl.attachShader(program, shader(gl.FRAGMENT_SHADER, fragment));
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  const uniforms = Object.fromEntries(
    ['model', 'meshScale', 'view', 'pixels', 'baseColor'].map(key => [key, gl.getUniformLocation(program,key)]),
  );

  function matrix([x,y,z,qx,qy,qz,w]) {
    return [
      1-2*(qy*qy+qz*qz), 2*(qx*qy+qz*w), 2*(qx*qz-qy*w), 0,
      2*(qx*qy-qz*w), 1-2*(qx*qx+qz*qz), 2*(qy*qz+qx*w), 0,
      2*(qx*qz+qy*w), 2*(qy*qz-qx*w), 1-2*(qx*qx+qy*qy), 0,
      x,y,z,1,
    ];
  }
  function multiply(a,b) {
    const out = new Float32Array(16);
    for (let col=0;col<4;col++) for (let row=0;row<4;row++) {
      for (let k=0;k<4;k++) out[col*4+row] += a[k*4+row] * b[col*4+k];
    }
    return out;
  }
  function origin(mesh) {
    const [r,p,y] = mesh.rpy.map(value => value/2);
    const [sr,sp,sy] = [Math.sin(r),Math.sin(p),Math.sin(y)];
    const [cr,cp,cy] = [Math.cos(r),Math.cos(p),Math.cos(y)];
    return matrix([...mesh.xyz, sr*cp*cy-cr*sp*sy, cr*sp*cy+sr*cp*sy,
      cr*cp*sy-sr*sp*cy, cr*cp*cy+sr*sp*sy]);
  }

  const buffers = [];
  let expected = 0, failed = 0;
  async function upload(mesh) {
    const request = await fetch(mesh.url);
    if (!request.ok) throw new Error('网格请求失败');
    const data = new DataView(await request.arrayBuffer());
    const faces = data.getUint32(80,true);
    if (84 + faces*50 !== data.byteLength) throw new Error('不是二进制 STL');
    const vertices = new Float32Array(faces*18);
    for (let i=0;i<faces;i++) {
      const start = 84 + i*50;
      for (let j=0;j<3;j++) for (let k=0;k<3;k++) {
        const index = i*18 + j*6 + k;
        vertices[index] = data.getFloat32(start+12+j*12+k*4,true);
        vertices[index+3] = data.getFloat32(start+k*4,true);
      }
    }
    const vao = gl.createVertexArray(), vbo = gl.createBuffer();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER,vbo);
    gl.bufferData(gl.ARRAY_BUFFER,vertices,gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0,3,gl.FLOAT,false,24,0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1,3,gl.FLOAT,false,24,12);
    buffers.push({mesh, vao, count:faces*3, origin:origin(mesh)});
  }
  return {
    load(meshes) {
      if (expected || !meshes.length) return;
      expected = meshes.length;
      for (const mesh of meshes) upload(mesh).catch(() => failed++);
    },
    draw(frames,width,height,dpr,pixel,yaw,tilt) {
      if (canvas.width !== Math.floor(width*dpr) || canvas.height !== Math.floor(height*dpr)) {
        canvas.width = Math.floor(width*dpr);
        canvas.height = Math.floor(height*dpr);
      }
      gl.viewport(0,0,canvas.width,canvas.height);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.DEPTH_TEST);
      gl.useProgram(program);
      gl.uniform4f(uniforms.view,Math.cos(yaw),Math.sin(yaw),Math.sin(tilt),Math.cos(tilt));
      gl.uniform2f(uniforms.pixels, 2*pixel/width, 2*pixel/height);
      for (const item of buffers) {
        const pose = frames?.[item.mesh.link];
        if (!pose) continue;
        gl.uniformMatrix4fv(uniforms.model,false,multiply(matrix(pose),item.origin));
        gl.uniform3fv(uniforms.meshScale,item.mesh.scale);
        gl.uniform3fv(uniforms.baseColor,item.mesh.link.startsWith('gripper') ? [.55,.63,.68] : [.39,.66,.84]);
        gl.bindVertexArray(item.vao);
        gl.drawArrays(gl.TRIANGLES,0,item.count);
      }
      return {loaded:buffers.length, total:expected, failed};
    },
  };
};
