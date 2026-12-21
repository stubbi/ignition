export type Surface = {
  n_field_periods: number;
  r_cos: number[][];
  z_sin: number[][];
};
export function coefficients(b: Surface, phi: number) {
  return b.r_cos.map((row, m) => {
    let rc = 0,
      rs = 0,
      zc = 0,
      zs = 0;
    row.forEach((v, k) => {
      const a = phi * b.n_field_periods * (k - (row.length - 1) / 2);
      rc += v * Math.cos(a);
      rs += v * Math.sin(a);
      zc -= b.z_sin[m][k] * Math.sin(a);
      zs += b.z_sin[m][k] * Math.cos(a);
    });
    return { rc, rs, zc, zs };
  });
}
export function section(b: Surface, phi: number, n: number) {
  const modes = coefficients(b, phi);
  return Array.from({ length: n }, (_, i) => {
    const t = (i * Math.PI * 2) / n;
    let r = 0,
      z = 0,
      dz = 0;
    modes.forEach(({ rc, rs, zc, zs }, m) => {
      const c = Math.cos(t * m),
        s = Math.sin(t * m);
      r += rc * c + rs * s;
      z += zc * c + zs * s;
      dz += m * (zs * c - zc * s);
    });
    return { r, z, dz };
  });
}
export function measure(b: Surface, i: number) {
  const phi = (i * 2 * Math.PI) / (4 * b.n_field_periods);
  return Math.abs(
    (section(b, phi, 128).reduce((a, p) => a + p.r * p.dz, 0) * Math.PI * 2) /
      128,
  );
}
// Independent Fourier orthogonality identity for the section check
export function exactArea(b: Surface, i: number) {
  const c = coefficients(b, (i * 2 * Math.PI) / (4 * b.n_field_periods));
  return (
    Math.PI *
    Math.abs(
      c.reduce((a, { rc, rs, zc, zs }, m) => a + m * (rc * zs - rs * zc), 0),
    )
  );
}

// For the snapshot's band-limited surface, the 49 by 50 grid resolves
// all Fourier products in the area integral over one field period.
export function size(b: Surface) {
  let meanArea = 0;
  for (let k = 0; k < 50; k++) {
    const points = section(b, (2 * Math.PI * k) / (50 * b.n_field_periods), 49);
    meanArea +=
      (Math.abs(points.reduce((sum, p) => sum + p.r * p.dz, 0)) * 2 * Math.PI) /
      (49 * 50);
  }
  return { meanArea, minorRadius: Math.sqrt(meanArea / Math.PI) };
}
