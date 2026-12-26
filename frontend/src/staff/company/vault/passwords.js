// Making a strong password, and saying how strong one is.
const LETTERS = ["abcdefghijkmnopqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789", "!@#$%^&*-_=+?"];
const random = (n) => { const a = new Uint32Array(1); const top = Math.floor(2 ** 32 / n) * n; do crypto.getRandomValues(a); while (a[0] >= top); return a[0] % n; };

export function newPassword(length = 18) {
  const all = LETTERS.join("");
  const out = LETTERS.map((p) => p[random(p.length)]);
  while (out.length < length) out.push(all[random(all.length)]);
  for (let i = out.length - 1; i > 0; i -= 1) { const j = random(i + 1); [out[i], out[j]] = [out[j], out[i]]; }
  return out.join("");
}
/** [word, colour, percent] */
export function strength(pw) {
  if (!pw) return null;
  const kinds = [[/[a-z]/, 26], [/[A-Z]/, 26], [/\d/, 10], [/[^A-Za-z0-9]/, 20]].reduce((n, [is, size]) => n + (is.test(pw) ? size : 0), 0);
  const bits = pw.length * Math.log2(Math.max(kinds, 2));
  return bits >= 75 ? ["Strong", "bg-emerald-600", 100] : bits >= 55 ? ["Good", "bg-emerald-500", 70] : bits >= 40 ? ["Fair", "bg-amber-500", 45] : ["Weak", "bg-red-600", 20];
}
