# Media Composer Worker (Fase 3) — FrameDen Studio
Worker perakitan berbasis **FFmpeg** yang menggabungkan:
1. Klip video per `SceneBlock`
2. Trek audio master (`-14.0 LUFS`) dari Modul Audio
3. Musik latar belakang dengan *auto-ducking*
4. Takarir `.srt` otomatis
Menjadi file video final `.mp4` siap unggah.
