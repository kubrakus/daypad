import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Cikti: ../ui/r/islands.js — yalnizca Daypad'in kendi kodu, kucultulmeden (okunur, gizlilik taramasina tam girer).
// React ise ucuncu taraf kutuphane olarak ui/vendor/ altinda (react*.production.min.js), window.React / window.ReactDOM.
export default defineConfig({
  plugins: [react({ jsxRuntime: 'classic' })],
  define: { 'process.env.NODE_ENV': '"production"' },
  build: {
    outDir: '../ui/r',
    emptyOutDir: true,
    sourcemap: false,
    minify: false,
    lib: { entry: 'src/main.tsx', name: 'DaypadIslands', formats: ['iife'], fileName: () => 'islands.js' },
    rollupOptions: {
      external: ['react', 'react-dom', 'react-dom/client'],
      output: { globals: { react: 'React', 'react-dom': 'ReactDOM', 'react-dom/client': 'ReactDOM' } },
    },
  },
});
