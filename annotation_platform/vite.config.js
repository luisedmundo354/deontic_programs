import { defineConfig } from 'vite';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  base: "/static/dist/",
  plugins: [tailwindcss()],
  build: {
    outDir: 'lift_annotations/static/dist',
    emptyOutDir: true,
    cssCodeSplit: false,
    rollupOptions: {
      input: {
        dashboard: 'frontend/dashboard.js',
        annotation: 'frontend/main.js',
        admin: 'frontend/admin.js',
        'uscis-checklist': 'frontend/uscis-checklist.js',
      },
      output: {
        entryFileNames: '[name].js',
        assetFileNames: assetMetadata => assetMetadata.names?.some(
          assetName => assetName.endsWith('.css')
        ) ? 'annotation.css' : '[name][extname]'
      }
    }
  }
});
