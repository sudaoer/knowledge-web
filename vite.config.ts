import vue from '@vitejs/plugin-vue';
import { defineConfig } from 'vitest/config';
import { cp, mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import { createReadStream } from 'node:fs';

const pdfAssets = ['cmaps', 'standard_fonts', 'wasm'];

export default defineConfig({
  root: 'frontend',
  plugins: [vue(), {
    name: 'pdf-reader-assets',
    async closeBundle() {
      const target = resolve('knowledge_web/static/pdfjs');
      await mkdir(target, { recursive: true });
      for (const name of pdfAssets) await cp(resolve('node_modules/pdfjs-dist', name), resolve(target, name), { recursive: true });
      await cp(resolve('knowledge_web/licenses'), resolve('knowledge_web/static/licenses'), { recursive: true });
    },
    configureServer(server) {
      server.middlewares.use('/pdfjs', (req, res, next) => {
        const path = decodeURIComponent((req.url || '').split('?')[0]);
        if (!/^\/(cmaps|standard_fonts|wasm)\/[a-zA-Z0-9._-]+$/.test(path)) return next();
        if (path.endsWith('.wasm')) res.setHeader('Content-Type', 'application/wasm');
        const stream = createReadStream(resolve('node_modules/pdfjs-dist', path.slice(1)));
        stream.on('error', () => next());
        stream.pipe(res);
      });
    },
  }],
  build: { outDir: '../knowledge_web/static', emptyOutDir: true },
  test: { environment: 'jsdom', include: ['**/*.test.ts'] },
});
