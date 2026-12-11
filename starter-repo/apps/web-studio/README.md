# Frontend Web Studio (Next.js + TypeScript) — FrameDen Studio

Direktori ini disiapkan untuk antarmuka pengguna **FrameDen Studio** (`framedenstudio`) yang mencakup:
- `/studio/audio` — Editor naskah berbasis blok kalimat, pemutar *waveform* (`wavesurfer.js`), dan panel *auto-mastering*.
- `/voice-vault` — Manajemen sampel rekaman pribadi dan preset gaya bicara.
- `/studio/image` *(Fase 2)* — *Storyboard* visual per adegan.
- `/studio/video` *(Fase 3)* — *Multi-track timeline* dan pratinjau hasil ekspor.

## Inisialisasi Proyek Frontend
```bash
npx create-next-app@latest . --typescript --tailwind --eslint --app --src-dir
npm install wavesurfer.js lucide-react
```
