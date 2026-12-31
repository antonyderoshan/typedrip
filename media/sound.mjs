// The whole soundtrack, synthesised: node sound.mjs out/sound.wav
import { writeFileSync } from 'node:fs'
const R = 48000, D = 25, N = R * D, L = new Float64Array(N), Rr = new Float64Array(N), send = new Float64Array(N)
let seed = 9; const noise = () => (seed = (seed * 16807) % 2147483647) / 1073741823.5 - 1
const add = (t0, len, f, gain = 1, pan = 0, wet = 0) => { const s = Math.round(t0 * R); for (let i = 0; i < len * R && s + i < N; i++) { const v = f(i / R) * gain; L[s + i] += v * (1 - Math.max(0, pan)); Rr[s + i] += v * (1 + Math.min(0, pan)); send[s + i] += v * wet } }
const TAU = Math.PI * 2
const thump = (t, g, f = 52) => { let ph = 0; add(t, .4, x => { ph += TAU * (f + 70 * Math.exp(-x * 45)) / R; return Math.sin(ph) * Math.exp(-x * 13) * Math.min(1, x * 400) }, g) }
const heart = (t, g) => { thump(t, g); thump(t + .24, g * .62, 46) }
const drip = (t, g = .3, f = 700, pan = 0) => { let ph = 0; add(t, .16, x => { ph += TAU * f * (1 + 2.1 * (x / .16) ** 1.6) / R; return Math.sin(ph) * Math.exp(-x * 26) * Math.min(1, x * 900) }, g, pan, .9) }
const hit = (t, g) => { thump(t, g, 64); let lp = 0; add(t, .22, x => { lp += (noise() - lp) * .22; return lp * Math.exp(-x * 26) }, g * 1.5, 0, .25) }
const key = (t, i) => { let lp = 0; add(t, .03, x => { const n = noise(); lp += (n - lp) * .5; return (n - lp) * Math.exp(-x * 190) }, .16, i % 2 ? .3 : -.3) }
const pour = (t, len, g) => { let a = 0, b = 0; add(t, len, x => { const k = x / len, c = .015 + .09 * Math.sin(Math.PI * k); a += (noise() - a) * c; b += (a - b) * c * 2; return b * Math.sin(Math.PI * Math.min(1, k)) ** .8 }, g, 0, .3) }
const pad = (t, len, fs, g) => fs.forEach((f, i) => add(t, len, x => (Math.sin(TAU * f * x) + .4 * Math.sin(TAU * f * 1.003 * x) + .22 * Math.sin(TAU * 2 * f * x)) * Math.min(1, x / .35) * Math.min(1, (len - x) / .9), g, i % 2 ? .35 : -.35, .5))

for (const t of [0, 1, 2]) heart(t, .55)
for (let i = 0; i < 8; i++) drip(1.15 + i * .085, .16, 520 + (i * 211) % 420, (i % 3 - 1) * .4)
hit(1.5, .6)
pour(2.35, 1, 5); for (const t of [3, 3.5, 4, 4.25]) hit(t, 1); pour(4.7, .8, 4)
const n = 31; for (let i = 0; i < n; i++) key(5.35 + i / n, i)
for (let i = 0; i < 4; i++) { hit(7 + i * .5, .85); drip(7.03 + i * .5, .14, 560 + i * 70) } drip(9, .28, 1000); heart(9.5, .55)
pour(10.1, .9, 5); for (const t of [10.75, 11.75, 12]) hit(t, 1); pour(12.7, .8, 4)
pour(13.35, 2, 5); { let ph = 0; add(13.4, 1.9, x => { ph += TAU * (70 + 150 * (x / 1.9) ** 2) / R; return Math.sin(ph) * Math.min(1, x * 6) * Math.min(1, (1.9 - x) * 30) }, .2) } drip(15.5, .5, 620); heart(15.6, .5)
hit(16.95, .8); for (let i = 0; i < 5; i++) { hit(17.75 + i * .42, .85); drip(17.77 + i * .42, .16, [523, 587, 698, 784, 1046][i]) }
pour(20.2, 1, 5); hit(21, 1); pad(21, 4, [73.4, 146.8, 220, 293.7, 440], .055); for (const t of [22, 23]) heart(t, .5)
;[22.95, 23.35, 23.7, 23.95].forEach((t, i) => drip(t, .26, 620 + i * 130, (i % 2 - .5) * .6))
pad(2.9, 2, [73.4, 110, 146.8], .05); pad(10.6, 2.3, [73.4, 110, 146.8], .05); pad(5, 5.3, [73.4, 146.8], .022); pad(13, 7.4, [87.3, 130.8, 174.6], .024)
// a small room: four combs into two all-passes
const room = seedD => { const o = new Float64Array(N); for (const d of [1557, 1617, 1491, 1422].map(x => x + seedD)) { const b = new Float64Array(d); let p = 0, lp = 0; for (let i = 0; i < N; i++) { const y = b[p]; lp = y * .7 + lp * .3; b[p] = send[i] + lp * .8; p = (p + 1) % d; o[i] += y * .25 } }
  for (const d of [225 + seedD, 556]) { const b = new Float64Array(d); let p = 0; for (let i = 0; i < N; i++) { const y = b[p], x = o[i]; b[p] = x + y * .5; o[i] = y - x * .5; p = (p + 1) % d } } return o }
const a = room(0), b = room(23); let peak = 0
for (let i = 0; i < N; i++) { const f = Math.min(1, (N - i) / (R * .5)); L[i] = Math.tanh((L[i] + a[i] * .5) * 1.15) * f; Rr[i] = Math.tanh((Rr[i] + b[i] * .5) * 1.15) * f; peak = Math.max(peak, Math.abs(L[i]), Math.abs(Rr[i])) }
const w = Buffer.alloc(44 + N * 4); w.write('RIFF', 0); w.writeUInt32LE(36 + N * 4, 4); w.write('WAVEfmt ', 8); w.writeUInt32LE(16, 16); w.writeUInt16LE(1, 20); w.writeUInt16LE(2, 22); w.writeUInt32LE(R, 24); w.writeUInt32LE(R * 4, 28); w.writeUInt16LE(4, 32); w.writeUInt16LE(16, 34); w.write('data', 36); w.writeUInt32LE(N * 4, 40)
for (let i = 0; i < N; i++) { w.writeInt16LE(Math.round(L[i] / peak * .6 * 32767), 44 + i * 4); w.writeInt16LE(Math.round(Rr[i] / peak * .6 * 32767), 46 + i * 4) }
writeFileSync(process.argv[2], w); console.log('peak before normalising', peak.toFixed(2))
