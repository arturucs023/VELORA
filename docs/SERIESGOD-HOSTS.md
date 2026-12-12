# Verificación de hosts de Seriesgod

Pruebas realizadas sobre los reproductores de la pestaña `embed-es` (castellano)
de Seriesgod, usando episodios de 2021-2026: *Percy Jackson* 1x1 y 3x2,
*Juego de tronos* 1x1, *The Last of Us* 1x1, *Fallout* 1x1 y 1x8, *Shogun*
1x10, *The Boys* 1x8, *Stranger Things* 1x8, *The Bear* 1x8, *One Piece* 1x8,
*Ahsoka* 1x8, *Loki* 1x6 y *The Mandalorian* 1x8.

| Host | Estado | Resultado |
| --- | --- | --- |
| **Vidara** | ✅ Integrado | HLS real; ya era el reproductor nativo de Seriesgod. |
| **Bysekoze** | ✅ Integrado | HLS 1080p. Exige captcha proof-of-work y playback cifrado AES-256-GCM; se resuelve con `bysekoze_resolve.js`. |
| Streamplay | ❌ Descartado | El embed carga, pero `/player-<id>-<tamaño>` responde `404 Not Found`. |
| Lulustream | ❌ Descartado | `File is no longer available as it expired or has been deleted.` |
| Voe | ❌ Descartado | `404 - No encontrado` en todos los enlaces probados. |
| Powvideo | ❌ Descartado | `powvideo.net` no resuelve DNS. |
| Streamtape | ❌ Descartado | HTTP 404 en todos los episodios probados. |
| Dsvplay / Doodstream | ❌ Descartado | `Video not found` / `File is no longer available`. |
| Streamsb / Upstream | ❌ Descartado | Fallo SSL/DNS del dominio. |
| HQQ.tv | ⚠️ No integrado | La página del reproductor carga, pero no se localizó el vídeo real (solo un m3u8 de anuncio). |
| Waaw.to | ⚠️ No integrado | La página carga; pendiente de extractor propio. |

## Cómo funciona Bysekoze

1. Se obtiene el embed `https://bysekoze.com/e/<code>`.
2. `POST /api/videos/<code>/captcha` devuelve `pow_nonce`, `pow_difficulty` y `pow_token`.
3. Se resuelve el proof-of-work `hash(nonce + ":" + contador)` con el hash propio de 512 palabras y dificultad 16.
4. `POST /api/videos/<code>/captcha/verify` devuelve un token de 30 minutos.
5. `POST /api/videos/<code>/playback` con `X-Captcha-Token` devuelve `key_parts`, `iv` y `payload`.
6. Se descifra AES-256-GCM y se obtiene el HLS de `sprintcdn`.

El HLS resultante se sirve a través del proxy local de VELORA con
`Referer: https://bysekoze.com/`, que es lo que exige el CDN.

## Requisito opcional

Bysekoze necesita **Node.js 18+** para ejecutar `bysekoze_resolve.js`.
Sin Node, VELORA sigue mostrando Vidara y el resto de fuentes; simplemente
omite Bysekoze.
