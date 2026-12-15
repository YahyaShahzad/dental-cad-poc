import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Dev only: serves the project's sample scans (1/..4/{upper,lower}.stl) at /mock-samples for the mock API.
// MOCK_SAMPLES_DIR defaults to the project-files folder two levels above frontend/.
function mockSamples(): Plugin {
  const dir = path.resolve(process.env.MOCK_SAMPLES_DIR ?? fileURLToPath(new URL('../../', import.meta.url)))
  type Mw = (req: { url?: string }, res: import('node:http').ServerResponse, next: () => void) => void
  const serve: Mw = (req, res, next) => {
        const m = /^\/([1-4])\/(upper|lower)\.stl$/.exec(req.url ?? '')
        if (!m) return next()
        const file = path.join(dir, m[1], `${m[2]}.stl`)
        if (!fs.existsSync(file)) { res.statusCode = 404; res.end('sample not found'); return }
        res.setHeader('Content-Type', 'model/stl')
        res.setHeader('Cache-Control', 'max-age=3600')
        fs.createReadStream(file).pipe(res)
  }
  return {
    name: 'mock-samples',
    configureServer(server) { server.middlewares.use('/mock-samples', serve) },
    configurePreviewServer(server) { server.middlewares.use('/mock-samples', serve) },
  }
}

export default defineConfig({
  plugins: [react(), mockSamples()],
  server: { proxy: { '/api': 'http://localhost:8000' } },
  preview: { proxy: { '/api': 'http://localhost:8000' } },
  test: { environment: 'node' },
} as Parameters<typeof defineConfig>[0])
