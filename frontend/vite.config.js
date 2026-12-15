import {defineConfig,loadEnv} from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig(({mode})=>{const env=loadEnv(mode,process.cwd(),'');const proxy={'/api':{target:env.HOTELGENIE_GATEWAY||'http://127.0.0.1:18367',changeOrigin:true},'/healthz':{target:env.HOTELGENIE_GATEWAY||'http://127.0.0.1:18367',changeOrigin:true}};return {plugins:[react()],server:{port:5173,strictPort:true,proxy},preview:{port:4173,strictPort:true,proxy}}});
