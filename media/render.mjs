// node render.mjs stills 0.5,3.6   |   node render.mjs film out.mp4 [sound.wav]
import puppeteer from 'puppeteer-core'
import { spawn, execFileSync } from 'node:child_process'
import { mkdirSync, rmSync } from 'node:fs'
const CHROME = process.env.CHROME ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
const FPS = 60, WORKERS = 4
const [mode, arg, sound] = process.argv.slice(2)
const open = async (url, w, h, dpr = 1) => {
  const b = await puppeteer.launch({ executablePath: CHROME, headless: true, args: ['--allow-file-access-from-files', '--force-color-profile=srgb'] })
  const p = await b.newPage()
  p.on('pageerror', e => { console.error('page error:', e.message); process.exitCode = 1 })
  await p.setViewport({ width: w, height: h, deviceScaleFactor: dpr })
  await p.goto(new URL(url, import.meta.url).href)
  await p.waitForFunction(() => window.ready)
  return [b, p]
}
mkdirSync('out', { recursive: true })
if (mode === 'stills') {
  const [b, p] = await open('film.html', 1920, 1080)
  for (const t of arg.split(',')) { await p.evaluate(t => render(t), +t); await p.screenshot({ path: `out/t${(+t).toFixed(2).padStart(5, '0')}.png` }) }
  await b.close()
} else if (mode === 'card') {
  // node render.mjs card 1080 out/card.png
  const [b, p] = await open('film.html', 1920, +arg, 2)
  await p.evaluate(h => card(h), +arg)
  await p.screenshot({ path: sound }); await b.close()
} else {
  const [b0, p0] = await open('film.html', 1920, 1080); const total = Math.round(await p0.evaluate(() => DUR) * FPS); await b0.close()
  const part = async w => {
    const from = Math.floor(total * w / WORKERS), to = Math.floor(total * (w + 1) / WORKERS)
    const ff = spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'image2pipe', '-c:v', 'mjpeg', '-r', FPS, '-i', '-', '-vf', 'scale=in_color_matrix=bt601:in_range=full:out_color_matrix=bt709:out_range=tv,format=yuv420p', '-color_range', 'tv', '-colorspace', 'bt709', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '8', '-pix_fmt', 'yuv420p', `out/part${w}.mp4`], { stdio: ['pipe', 'inherit', 'inherit'] })
    const [b, p] = await open('film.html', 1920, 1080)
    for (let f = from; f < to; f++) {
      await p.evaluate(t => render(t), f / FPS)
      const img = await p.screenshot({ type: 'jpeg', quality: 97, optimizeForSpeed: true })
      if (!ff.stdin.write(img)) await new Promise(r => ff.stdin.once('drain', r))
    }
    await b.close(); ff.stdin.end(); await new Promise((r, x) => ff.on('close', c => c ? x(new Error('ffmpeg ' + c)) : r()))
  }
  await Promise.all([...Array(WORKERS).keys()].map(part))
  const { writeFileSync } = await import('node:fs')
  writeFileSync('out/parts.txt', [...Array(WORKERS).keys()].map(w => `file part${w}.mp4`).join('\n'))
  execFileSync('ffmpeg', ['-v', 'error', '-y', '-f', 'concat', '-i', 'out/parts.txt', ...(sound ? ['-i', sound] : []), '-c:v', 'libx264', '-preset', 'slow', '-crf', '17', '-pix_fmt', 'yuv420p', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709', ...(sound ? ['-c:a', 'aac', '-b:a', '192k', '-shortest'] : []), '-movflags', '+faststart', arg], { stdio: 'inherit' })
  for (let w = 0; w < WORKERS; w++) rmSync(`out/part${w}.mp4`); rmSync('out/parts.txt')
}
