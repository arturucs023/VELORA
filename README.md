# VELORA

Centro multimedia y descargador local para **AllDebrid**, con dos caras:

- **CLI** para añadir magnets, `.torrent` o enlaces de hosts compatibles (1fichier, Mega, etc.) y descargarlos.
- **App web local** con catálogo de películas/series, pósters, fichas, búsqueda de fuentes vía addons de Stremio (Torrentio por defecto), biblioteca local y reproductor integrado (VLC opcional como respaldo).

No es un addon de Kodi: se ejecuta en tu PC y se abre en el navegador. AllDebrid resuelve el torrent o el enlace del host; la app descarga el archivo o lanza el enlace directo en el reproductor.

## Qué incluye

- Catálogo y metadatos en castellano: **TMDB** para títulos, sinopsis, reparto y dirección (con enlace a la ficha de cada persona en TMDB), pósteres y episodios; **Wikidata/Wikipedia** como respaldo sin configurar nada.
- Búsqueda en castellano y por título original; los resultados se completan con TMDB, Wikidata y Cinemeta.
- Búsqueda avanzada por año, género, idioma original, nota mínima, duración y orden.
- Portada editorial con hero enriquecido y **rotatorio cada 5 s** entre seis películas **elegidas al azar del catálogo vivo en cada carga** (sin lista fija en código), con puntos de navegación, pausa al ocultar la pestaña y respeto a `prefers-reduced-motion`. Al terminar cada ciclo pide otras seis a `/api/hero` (excluyendo las actuales) y las cambia sin recargar la página. Rail de colecciones, joyas ocultas y jerarquía entre catálogo, colección y selección editorial.
- Página de **Colecciones** con décadas, directores, géneros, cine español, animación y series.
- **Mi lista** persistente: guardadas, pendientes y vistas, con pestañas y filtro por título dentro de la Biblioteca.
- Página de catálogo completa por popularidad o valoración, con rejilla responsive y paginación.
- **Apartado Anime**: solo animación japonesa (género Animación + idioma original japonés), con pestañas **Películas** y **Series**, órdenes Populares/Mejor valoradas/Recientes, paginación y rail de anime en la portada. Las fichas de anime pueden usar **AnimeAV1**, **AnimeD23**, **PelisPedia**, **VerAnimes** y **JKAnime** en VOSE.
- Búsqueda de fuentes con **Torrentio** y cualquier otro addon de Stremio que devuelva `streams` para un IMDb ID.
- **Reproductor integrado**: el botón **Ver** abre HLS/MP4 dentro de la app, en un reproductor propio embebido (`/static/player.html`, hls.js + `<video>`), sin lanzar VLC. VLC queda como botón de respaldo. Los **MKV/AVI** se preparan en el servidor con ffmpeg: se copia el vídeo H.264 y se convierte el audio a AAC; si el códec no es compatible (AVI/MPEG-4/HEVC), se transcodifica a H.264/AAC y se sirve un HLS temporal. La biblioteca local se sirve con Range desde `/api/local/media`.
- **Streaming directo** con **Auto-Scraper** (HLS/MP4 de Vidsrc, Vexo, Internet Archive, Braflix...), servido por un proxy local para que VLC no falle por TLS/cabeceras.
- **TubePelis Castellano**: busca la ficha exacta en `/categoria/castellano`, exige que la página diga `Español Castellano` y resuelve su reproductor **Doodstream** a MP4 directo. Las fichas Latino se descartan.
- **PlayLatinSRC Castellano**: catálogo por IMDb con versiones Latino/Castellano/Subtitulado. Se pide `?lang=castellano`, se extrae el token del HTML y se consulta `/api/embed-links`; solo se aceptan fuentes `version=castellano` y, en series, `tv.version=castellano`. Resuelve **Supervideo** (HLS), **Doodstream** (MP4) y **Mixdrop** (MP4). Dropload se omite porque su HLS queda ligado a la sesión y devuelve 403 al proxy.
- **DescargasDD Castellano (sin cuenta)**: foro XenForo (`descargasdd.info`) con enlaces abiertos a invitados. Busca con `/search/search?keywords=...`, abre los hilos y extrae **1fichier, Mega y MediaFire**; AllDebrid los valida y desbloquea. Descarta hilos exclusivamente latinos, archivos RAR/ZIP y, en series, los episodios que no coinciden con el nombre del archivo. No necesita cookie ni login.
- **PelisForte Castellano**: portal Torofilm con pestañas Castellano/Latino/Subtitulado. Solo se aceptan las opciones **Castellano** y se resuelven **Vidara** y **Okhd** a HLS; Byse y PlayMogo se omiten para no mostrar botones muertos.
- **VerPeliculasOnline Castellano**: catálogo DooPlay con opciones **Español**, Latino y Subtitulada. Solo se acepta la opción **Español** y se resuelve su host **Voe** a HLS; las fichas antiguas que usan HQQ se omiten. El sitio está detrás de Cloudflare y la sesión se renueva con `node scripts/refresh_verpeliculasonline_cf.js` (Node.js 22+).
- **PelisPedia Castellano y VOSE**: portal Torofilm con opciones **Castellano**, Latino y VOSE. Se usa solo **Castellano** y, en anime, también **VOSE**. El host **Fastream** entrega HLS con un token ligado al fingerprint TLS; el proxy lo sirve con `curl_cffi` para evitar el 403.
- **PelisGO Castellano**: películas y series con enlaces por idioma; se acepta solo **Castellano** y el host **Voe**. Usa Cloudflare + sesión de invitado (`POST /api/session/sync`) y se renueva con `node scripts/refresh_pelisgo_cf.js` (Node.js 22+). En series, la mayoría del catálogo solo tiene Latino; las que no tienen Voe Castellano no devuelven fuente.
- **Cine Libre Online ESP/ENG**: blog de cine clásico en dominio público con enlaces a **YouTube**. yt-dlp extrae las pistas HLS de vídeo y audio; la app sirve un master HLS local con el audio como pista separada para que VLC lo reproduzca sin ffmpeg. Se aceptan audios en español o inglés, se descartan los enlaces latino/VOSE y las fichas de varias partes se ofrecen como `Parte 1`, `Parte 2`, etc.
- **Máximo castellano**: **Peerflix** y **Spanish Streams** se consultan siempre y aportan decenas de torrents `[ESP]` con seeders, tamaño y calidad (hasta 80+ fuentes castellanas en un solo título).
- **Fuentes ONLINE validadas**: antes de abrir VLC se comprueba el proxy local; si la fuente caducó o devuelve 403/404/502, se avisa en la app en vez de lanzar un MRL muerto. En PlayLatinSRC se excluye Dropload (HLS ligado a la sesión que devuelve 403 al proxy); quedan Supervideo (HLS), Doodstream y Mixdrop (MP4).
- **PoseidonHD2**: enlaces de host **1fichier en castellano** y reproductores online **Voe, Vidara y Doodstream** para películas. Los hosts se validan con AllDebrid y los online se sirven por el proxy HLS/MP4 local.
- Selector de **proveedor** en el modal de fuentes (`Wolfmax4k`, `MejorTorrent`, `1337x`, `Vidara`, `Vexo`, `1fichier`, etc.).
- Etiquetas claras por tipo de fuente: **ONLINE** (HLS/MP4), **HOST** (1fichier/servidor) y **TORRENT** (AllDebrid).
- Búsqueda de fuentes en paralelo con límite global de 15 s: si un addon se atasca, se muestran las fuentes que ya llegaron y se avisa de que la lista puede estar incompleta.
- **Tor/Mullvad/proxy opcional**: `web --tor` detecta el SOCKS de Tor Browser o de Brave; `web --mullvad` usa el SOCKS5 de la app de Mullvad en `10.64.0.1:1080`; y `--proxy socks5h://...` acepta cualquier otro. AllDebrid, TMDB y Cinemeta quedan fuera del circuito.
- **Búsqueda extensa** (hasta 30 s) para títulos con proveedores lentos: reintenta con más margen; en anime no fuerza el filtro a castellano para no ocultar el VOSE.
- **Filtro de idioma**: se muestran fuentes en **castellano [ESP]** o **inglés [ENG]**. En anime se admite además **VOSE** (japonés subtitulado al español), siempre etiquetado como VOSE y nunca como castellano. El latino, el multiaudio sin ESP/ENG y cualquier otro idioma se descartan antes de llegar a la interfaz.
- Fuentes con calidad, tamaño, seeders, proveedor y etiqueta de idioma `ESP`/`ENG`/`VOSE`.
- **Seriesgod + Vidara + Bysekoze** para series con reproductor en castellano: se usa la pestaña `Español` (nunca `Latino`). Vidara entrega HLS directo; Bysekoze resuelve su captcha proof-of-work y descifra el playback AES-256-GCM para sacar un HLS 1080p. Bysekoze requiere **Node.js 18+**; si no está instalado, Vidara sigue funcionando.
- **AnimeAV1 VOSE**: para anime, busca por título español, original y alias ingleses de TMDB; usa **solo la variante SUB** (nunca el DUB latino) y resuelve **Zilla** y **Voe** a HLS. La fuente se etiqueta `VOSE` y el filtro de idioma permite aislarla.
- **AnimeD23 VOSE**: usa la ficha del anime y el player **Mytsumi**, que expone el MP4 SUB de Archive.org. Descarta explícitamente los archivos `.CAST.mp4` y `.LAT.mp4`; la fuente se etiqueta `VOSE` y se sirve por el proxy local.
- **VerAnimes VOSE**: busca en `/animes?buscar=`, usa solo la versión SUB (descarta cualquier ficha con `latino`) y resuelve **Voe** y **Byse** a HLS. Las opciones se cargan por `POST /process` y los iframes vienen en hexadecimal.
- **JKAnime VOSE**: usa solo la versión **Sub Español** (`lang=1`), descarta la página latina y resuelve **Voe** y **Bysekoze** desde el array `servers` del episodio. Streamwish, Mixdrop, Mp4upload, Streamtape, Doodstream, Mega y Mediafire se omiten.
- **Archivo Palantir**: catálogo histórico de 29.991 películas y 9.042 series (39.033 títulos) recuperado de la base Moria, con búsqueda por título en castellano, categorías y orden. Solo metadatos: los enlaces originales de 1fichier están muertos.
- Descarga con **AllDebrid** de magnets, torrents y enlaces de hosts.
- **Nube de AllDebrid**: enlaces guardados y recientes de tu cuenta para ver o descargar directamente, sin torrents.
- Descarga local con reanudación, verificación de tamaño, progreso y reintentos.
- Reproducción directa con VLC/mpv sin descargar el archivo completo.
- Biblioteca local que escanea tus carpetas, agrupa series por `SxxExx`, busca pósters y reproduce.
- Historial de trabajos persistente y sincronización con los magnets que ya tengas en AllDebrid.
- Interfaz oscura y editorial basada en **`DESIGN.md`**, con tipografías locales, intro cinematográfica, animaciones de entrada, hover editorial, flechas en los rails, foco visible, navegación por teclado y `prefers-reduced-motion`.
- **UTF-8** de extremo a extremo: consola Windows, HTML, JSON, cachés y nombres de archivo.
- **Biblioteca personal** enriquecida con portadas, filtros y estados; `watchlist.json` se guarda solo en tu equipo.
- Todo local: escucha en `127.0.0.1` por defecto, sin cuentas ni telemetría.

## Requisitos

- Windows, Linux o macOS.
- **Python 3.10+**.
- Cuenta de **AllDebrid con premium** para magnets/torrents y para la mayoría de hosts.
- **VLC** o **mpv** son opcionales: el reproductor integrado cubre HLS/MP4 y transcodifica MKV/AVI. Se usan como respaldo si el formato o el transcodificador fallan.
- **ffmpeg** incluido mediante `imageio-ffmpeg` (se instala con las dependencias; no hace falta instalarlo aparte).
- Conexión a internet.

## Instalación rápida (Windows)

Desde PowerShell, en la carpeta del proyecto:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

O ejecuta el instalador:

```powershell
.\instalar.ps1
```

Después puedes usar el lanzador:

```powershell
.\debrid-pelis.cmd login
.\debrid-pelis.cmd web
```

## Primer arranque

1. Guarda tu API key de AllDebrid:

   ```powershell
   python -m debrid_pelis login
   ```

   El comando abre el flujo PIN de AllDebrid y guarda la key en tu carpeta de usuario. También puedes pegar una key existente:

   ```powershell
   python -m debrid_pelis login --key
   ```

   También se puede configurar desde la propia app web, en **Ajustes → API key**, o con la variable de entorno `ALLDEBRID_API_KEY` (tiene prioridad).

2. Arranca la interfaz:

   ```powershell
   python -m debrid_pelis web
   ```

   Se abre `http://127.0.0.1:8765`. Opciones:

   ```powershell
   python -m debrid_pelis web --port 9000 --no-browser
   ```

3. Opcional: instala VLC solo como respaldo para formatos que el transcodificador no pueda preparar. También puedes indicar su ruta en **Ajustes**:

   <https://www.videolan.org/vlc/>

### Metadatos en castellano

La app funciona sin configurar nada: usa **Wikidata/Wikipedia** para títulos, sinopsis y búsqueda en castellano. Para el nivel completo (episodios, reparto y pósteres de las fichas) puedes añadir una **API key gratuita de TMDB**:

1. Crea una cuenta en <https://www.themoviedb.org/>.
2. Entra en <https://www.themoviedb.org/settings/api> y solicita una API key (plan gratuito).
3. Pega la **API key (v3)** en **Ajustes → Metadatos en castellano**.

También puedes usar la variable de entorno `TMDB_API_KEY`, que tiene prioridad sobre la key guardada. El token v4 de lectura no es necesario. La key se guarda en `config.json`; no la compartas.

Este producto usa la API de TMDB, pero no está avalado ni certificado por TMDB.

## La app web

- **Inicio**: hero editorial con sinopsis, duración y géneros; filas de películas/series populares y mejor valoradas en IMDb, además de las descargas activas.
- **Catálogo**: rejillas completas por popularidad o valoración IMDb, con pestañas Películas/Series y enlaces a cada ficha.
- **Buscar**: búsqueda de títulos; ficha con sinopsis, reparto y dirección enlazados a TMDB, temporadas y episodios, además de títulos relacionados por género.
- **Fuentes**: en una ficha de película o en cada episodio, el botón **Buscar fuentes** consulta los addons. Cada resultado tiene:
  - **Ver**: AllDebrid prepara el torrent, genera el enlace directo y lo abre en el reproductor integrado. No ocupa espacio en disco.
  - **Descargar**: AllDebrid lo prepara y la app lo descarga a la carpeta de descargas.
- **Descargas**: cola con progreso de AllDebrid, progreso local, velocidad, cancelar, reintentar, reproducir y quitar. También tiene un formulario para pegar un magnet o un enlace de 1fichier a mano.
- **Nube**: enlaces guardados y recientes de tu cuenta de AllDebrid. Los enlaces de hosts (1fichier, MediaFire, Mega...) se desbloquean y se reproducen o descargan directamente, sin torrents. Para ver los recientes hay que activar el registro de historial en AllDebrid.
- **Biblioteca**: escanea las carpetas configuradas, agrupa películas y series, muestra pósters y permite reproducir lo descargado. El botón **Actualizar** fuerza un reescaneo.
- **Ajustes**: carpetas, addons, reproductor, ruta de VLC, API key de AllDebrid y API key opcional de TMDB.

> Con TMDB configurado, los títulos, sinopsis, reparto, pósteres y episodios salen en castellano. Sin TMDB, Wikidata/Wikipedia traducen títulos y sinopsis; los textos de episodios pueden quedar en el idioma del catálogo original.

> Si buscas una película antigua, prueba su título en castellano (“El padrino”, “El planeta de los simios”) o el original. La búsqueda consulta TMDB cuando está configurado y, si no, Wikidata + Cinemeta.

Los magnets que uses con **Ver** también quedan en tu cuenta de AllDebrid. Puedes importarlos al historial local con `python -m debrid_pelis sync` y borrarlos con `rm` cuando ya no los necesites.

### Archivo Palantir (opcional)

El catálogo de Palantir 3 **no se incluye en este repositorio**: es un volcado de terceros, ocupa cientos de MB y puede contener datos que no deben publicarse.

Si tienes un `catalog.db` limpio, colócalo en:

```text
debrid_pelis/palantirBD/catalog/catalog.db
```

o indica su ruta con `PALANTIR_CATALOG_DB` / `archive_db_path` en `config.json`. Sin ese archivo la app funciona normalmente; solo la sección **Archivo** muestra un aviso hasta que lo añadas.

No publiques `palantirBD/userdata`: contiene claves de AllDebrid/Trakt de la instalación original. La app solo necesita `catalog/catalog.db`.

### Fuentes y addons

Por defecto se usa:

```text
https://torrentio.strem.fun/
```

Puedes pegar en Ajustes la URL base o su `manifest.json`. Si usas una configuración de Torrentio con proveedores/idiomas concretos, pega la URL configurada que te da su web. La app consulta:

```text
{addon}/stream/{movie|series}/{imdb_id}.json
```

Para series añade `:temporada:episodio`, por ejemplo `tt0944947:1:1`. Se aceptan varios addons, uno por línea.

La app descarta cualquier fuente que no declare **castellano [ESP]** o **inglés [ENG]**. En anime se admite además **VOSE** (japonés subtitulado al español), pero solo desde los proveedores de anime y etiquetado como `VOSE`; nunca se presenta como castellano ni se mezcla con ESP/ENG. Los subtítulos sueltos o el VOSE de películas y series no anime se siguen descartando. Las etiquetas `ESP`/`ENG`/`VOSE`, el selector de idioma y el selector de **proveedor** del modal permiten separar los grupos.

**Plex VOD no se integra:** su catálogo en español usa FairPlay/Widevine y el subconjunto HLS sin DRM es inglés u otros idiomas. **DoramasYT** (solo Sub Español/Latino) y **Cinedeantes2** (sin ficha ni idioma por película) también quedan fuera como proveedores generales. El detalle y las alternativas están en `docs/SITE-TRIAGE.md`.

### Streaming directo y hosts

- **ONLINE**: Auto-Scraper devuelve URLs HLS/MP4 reales. La app las registra en un proxy local y reescribe el manifiesto HLS; el reproductor integrado habla solo con `127.0.0.1`.
- **HOST**: PoseidonHD2 expone enlaces 1fichier de la pestaña Española. La app extrae el enlace real y lo valida con `link/infos` de AllDebrid; si está caído, no se muestra.
- **TORRENT**: Torrentio sigue disponible para títulos sin fuente online/host, con el filtro ESP/ENG.

### Reproductor integrado

El botón **Ver** ya no lanza VLC: abre un modal con un reproductor propio embebido (`/static/player.html`, un iframe del mismo origen que carga `hls.js` y `<video>`). Así el HLS y los MP4 quedan aislados de la lógica de la página principal.

- **HLS** se reproduce con `hls.js` (Chrome, Edge, Brave, Firefox); Safari usa HLS nativo.
- **MP4/WebM** se reproducen con el elemento `<video>` y el proxy local existente.
- **Host 1fichier/Mega/MediaFire** se resuelven con AllDebrid y, si el archivo es MP4, se abre en el mismo modal.
- **MKV/AVI**: el navegador no los reproduce directamente. La app lanza `ffmpeg` (portátil vía `imageio-ffmpeg`) y genera un HLS fMP4 temporal. Si el vídeo ya es H.264 se copia sin recomprimir y solo se convierte el audio a AAC; para AVI/MPEG-4/HEVC se transcodifica a H.264/AAC. El primer segmento puede tardar unos segundos; si falla, quedan **Abrir en VLC** y **Descargar**.
- **Biblioteca local**: los botones Reproducir sirven el archivo con `/api/local/media` y soporte de `Range`; MP4/WebM van directos al reproductor y MKV/AVI pasan por el transcodificador.
- El reproductor conserva el proxy HLS/MP4 actual, así que no hay que exponer CDNs ni cabeceras al navegador.

### Seriesgod y Vidara

Para series, la app consulta Seriesgod con el título y año de la ficha. Si encuentra la serie y el episodio, usa únicamente la pestaña **Español** (`embed-es`), nunca `embed-mx` (Latino), y resuelve el host **Vidara** a un HLS real. La reproducción se abre en el reproductor integrado (o en VLC/mpv desde su botón de respaldo), sin pasar por AllDebrid. Si el episodio no tiene Vidara en castellano, no se añade fuente online y se mantienen las fuentes ESP/ENG de Torrentio.

Las fuentes HLS no se descargan: se marcan como solo reproducción. Para que VLC no tenga que negociar TLS con el CDN de Vidara, la app sirve un proxy HLS local que reescribe el manifiesto y reenvía los segmentos por `127.0.0.1`.

### PelisForte y Torofilm

PelisForte usa el tema **Torofilm** y separa las opciones por idioma. La app busca la ficha por título y año, descarta `Español Latino` y `Subtitulado`, y resuelve solo las opciones **Castellano** de **Vidara** (HLS) y **Okhd** (JWPlayer → HLS). Byse y PlayMogo se omiten porque requieren atestación de dispositivo o captcha. El triaje completo de las 105 webs revisadas está en `docs/SITE-TRIAGE.md`.

### VerPeliculasOnline y Cloudflare

VerPeliculasOnline (`verpeliculasonline.net`) responde con un *managed challenge* de Cloudflare. La app no intenta resolverlo en cada petición: reutiliza una cookie `cf_clearance` obtenida una vez en un navegador real.

1. Ejecuta `node scripts/refresh_verpeliculasonline_cf.js` (requiere Node.js 22+).
2. Se abre Edge/Chrome en modo visible; si Cloudflare pide verificación, complétala en la ventana.
3. El script guarda la cookie y el User-Agent exactos en `%APPDATA%/debrid-pelis/verpeliculasonline.json`.
4. El proveedor lee esa sesión en cada búsqueda. Si Cloudflare la invalida, el modal muestra el error y basta con repetir el script.

La cookie está ligada a la IP pública y al User-Agent; si cambias de red, renueva la sesión. El proveedor usa solo la opción **Español** de **Voe** (HLS por el proxy local). Las fichas que solo ofrecen HQQ se omiten para no crear botones muertos.

### PelisPedia y Fastream

PelisPedia (`pelispedia.is`) usa el tema **Torofilm**. Sus fichas separan los reproductores en **Castellano**, **Latino** y **VOSE**; la app descarta Latino y usa Castellano. En títulos de anime se añade también la opción VOSE, etiquetada como tal. Las series siguen el patrón `/capitulo/<slug>-temporada-N-capitulo-M/`.

El host **Fastream** (`fastream.to`) devuelve un HLS cuyo token está ligado al fingerprint TLS de la página que lo generó. Por eso el proveedor y el proxy local comparten `debrid_pelis/web/fastream.py` y hacen las peticiones con `curl_cffi` e `impersonate="chrome"`. Si el proxy usara `requests`, el CDN respondería 403. No hay login ni captcha.

### VerAnimes y Byse

VerAnimes (`wwv.veranimes.net`) mezcla versiones SUB y Latino. La app descarta cualquier resultado con `latino` en el título o la URL y usa solo la versión SUB. El episodio se localiza en `/ver/<slug>-<n>`; las opciones del reproductor se cargan con `POST /process` y las URLs de los iframes vienen codificadas en hexadecimal.

Se resuelven **Voe** (HLS 720p) y **Byse** (HLS 720p/1080p con el helper Node de Seriesgod). Filemoon, Streamwish, Mixdrop, Uqload, Mp4upload y Doodstream se omiten para no mostrar botones muertos. Las fichas recién emitidas que aún no tienen opciones no devuelven fuente.

### PelisGO y la sesión de invitado

PelisGO (`pelisgo.online`) es una SPA Next.js detrás de Cloudflare. La cookie `cf_clearance` se guarda en `%APPDATA%/debrid-pelis/pelisgo.json` con `node scripts/refresh_pelisgo_cf.js`. Además, la API de reproducción exige una sesión de invitado: `POST /api/session/sync` devuelve un `sid` que se envía como `x-session-id`.

El buscador es `/search?q=`. La ficha expone un `contentId`; `GET /api/movies/<id>/stream` devuelve los enlaces con su idioma. Solo se aceptan los de **Castellano** y el host **Voe** (HLS 720p/1080p). Lulustream, Filemoon, Okru, Netu y Doo se omiten para no crear botones muertos.

En series, la ficha incluye las temporadas y los IDs de episodio; la reproducción se pide a `GET /api/series/episode/<episode_id>/stream`. Se aplica el mismo filtro **Castellano + Voe**. La mayoría de las series del catálogo solo tienen Latino o Castellano en Filemoon/KeKi/Okru, así que no devuelven fuente; *Arcane* sí tiene Voe Castellano y se resuelve por episodio. Las series no se mezclan con las películas: el modal pide temporada y episodio.

### Cine Libre Online y YouTube

Cine Libre Online (`cinelibreonline.com`) es un blog de Blogger dedicado a cine clásico y de dominio público. Cada ficha enlaza a uno o varios vídeos de YouTube, a veces con una versión en español y otra en inglés, y en ocasiones partida en dos.

La app busca en el feed de Blogger (`/feeds/posts/default?q=`) y lee el contexto de cada enlace para distinguir `(versión en español)` de `(versión original en inglés)`. Después pide a **yt-dlp** las pistas HLS del vídeo y del audio. YouTube no ofrece un MP4 con audio y vídeo juntos, así que la app construye un master HLS local con `#EXT-X-MEDIA` para el audio y lo sirve a través del proxy; VLC recibe vídeo y audio por `127.0.0.1`. No hace falta ffmpeg ni descargar la película.

Los enlaces latino, VOSE o de audio en otros idiomas se descartan. Las fichas con varias partes devuelven una fuente por parte. Solo se resuelven **películas**; el sitio no tiene series. yt-dlp se instala con las dependencias del proyecto.

### DescargasDD y XenForo

DescargasDD (`descargasdd.info`) es un foro XenForo en Castellano con enlaces **1fichier, Mega y MediaFire** visibles para invitados. No requiere cookie, cuenta ni helper de login.

1. La app consulta `/search/search?keywords=<título>&o=date`; XenForo redirige a `/search/<id>/?q=...` y devuelve hasta 20 hilos.
2. Se descartan los hilos del **Videoclub Latino** y los títulos con `[Latino]`, `[Lat-Cas-Ing]`, `[LC]` o `[Dual]` sin confirmación de castellano. Se puntúan por título, año, temporada y episodio.
3. De cada post se leen las líneas **Audio/Idioma**: si aparece `Español Latino` o cualquier pista latina, el hilo se descarta aunque el título diga `Dual` o `Castellano`. Solo pasan los que declaran **Castellano**, **Español de España** o pertenecen al Videoclub Castellano sin pista latina.
4. Se abren hasta siete hilos en paralelo y se extraen los hosts. Los 1fichier tienen prioridad sobre Mega/MediaFire para que las partes RAR no tapen el enlace bueno.
5. AllDebrid valida cada enlace y devuelve el nombre real del archivo. Se omiten RAR/ZIP/7z y, en series, los archivos cuyo `S01E02`, `1x02` o `Cap 2` no coincide con el episodio pedido.

El antiguo foro vBulletin (`descargasdd.org`) y su cookie quedan retirados: el dominio nuevo no pide sesión y expone los enlaces directamente.

### Tor y proxies

Si tu red bloquea `descargasdd.info` o el resto de dominios de Cloudflare, puedes salir por Tor:

1. Abre Tor Browser y déjalo abierto, o lanza Brave en modo Tor:
   ```powershell
   & "C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe" --tor
   ```
2. Arranca VELORA con detección automática:
   ```powershell
   .\.venv\Scripts\python.exe -m debrid_pelis web --tor
   ```
   También puedes indicar el proxy a mano:
   ```powershell
   .\.venv\Scripts\python.exe -m debrid_pelis web --proxy socks5h://127.0.0.1:9150
   ```

La app busca SOCKS en `9050`, `9150`, `9350` y en el puerto aleatorio que abre Brave. AllDebrid, TMDB, Cinemeta y el servidor local se excluyen con `NO_PROXY` para que la validación de hosts y el catálogo sigan yendo directos.

Notas:

- Si Brave reinicia Tor, cambia el puerto; vuelve a arrancar la app con `--tor`.
- Algunos nodos de salida están bloqueados por LiteSpeed y devuelven `403 Forbidden`; usa **New Tor identity** en Brave y reinicia la app.
- Las cookies de **PelisGO** y **VerPeliculasOnline** están ligadas a la IP directa. Si sales por Tor, Cloudflare las rechaza; esos dos proveedores siguen necesitando la red directa y su cookie renovada.
- `PySocks` se instala con las dependencias y permite que los proveedores que usan `requests` también salgan por SOCKS.

#### Mullvad

Mullvad no necesita que uses su API para esto: la app de escritorio expone un **SOCKS5 local en `10.64.0.1:1080`** mientras está conectada.

1. Instala Mullvad, inicia sesión y conéctate a un servidor WireGuard.
2. Arranca VELORA:
   ```powershell
   .\.venv\Scripts\python.exe -m debrid_pelis web --mullvad
   ```

La app comprueba el SOCKS y lo usa solo para los proveedores; AllDebrid, TMDB y Cinemeta siguen yendo directos con `NO_PROXY`. Si cambias de servidor en la app de Mullvad, el proxy local no cambia y **no hace falta reiniciar VELORA**.

Mullvad suele dar menos CAPTCHAs y 403 que Tor porque el proxy tiene una IP de salida fija por servidor. Si un servidor está bloqueado, cambia de ubicación en Mullvad y vuelve a buscar fuentes.

AllDebrid puede responder `AUTH_BLOCKED` la primera vez que detecta la IP de Mullvad y enviar un correo de confirmación. Confirma esa ubicación y mantén el mismo servidor; si cambias de relay, AllDebrid puede pedir otra confirmación.

La API pública de Mullvad (`api.mullvad.net`) sirve para listar relays o gestionar dispositivos, pero no es un proxy: el tráfico sigue saliendo por el túnel/SOCKS de la app.

### HDFull (investigación cerrada)

HDFull tiene un buscador y un catálogo en castellano accesibles, pero **no se usa como fuente de vídeo**:

- Sus páginas de película exponen un MP4 en `/vod-movie/v1/...` con cabecera válida, pero el cuerpo (`mdat`) está lleno de ceros. Se comprobó en varios offsets y títulos: no hay vídeo real.
- Los episodios usan el mismo endpoint con `?d=duración&q=calidad`; también devuelven un archivo vacío.
- `/go/s1` y `/go/s2` son redirecciones publicitarias, no reproductores.
- Por eso no se integran sus enlaces: sería ofrecer botones que no reproducen nada.

### 1fichier y otros hosts

En **Descargas** puedes pegar directamente un enlace de 1fichier (o de cualquier host soportado por AllDebrid). La app llama a `link/infos` para validar y obtener nombre/tamaño, y a `link/unlock` para generar la descarga. Si el enlace tiene contraseña, indícala en el campo correspondiente.

### Enlaces directos vs torrents

Los addons tipo Palantir no tienen un catálogo propio: consultan webs/índices de streaming, extraen enlaces de hosts (1fichier, Streamtape, Mega...) y los pasan a AllDebrid para desbloquearlos. Kodi reproduce el enlace directo; por eso no hay que esperar a un torrent.

Esta app hace lo mismo cuando le das un enlace de host o cuando encuentra un `stream` con `url` directa en un addon de Stremio. Con Torrentio, en cambio, la fuente es un torrent: si AllDebrid ya lo tiene cacheado se ve rápido; si no, tiene que descargarlo a su nube y puede tardar o fallar si no hay seeds.

Para añadir búsqueda automática de enlaces de hosts haría falta un scraper por web (cada una cambia y hay que mantenerla). El sistema de fuentes ya acepta addons que devuelvan `url` directa, no solo `infoHash`, y ahora también fuentes `direct` reproducibles sin AllDebrid (Seriesgod/Vidara).

## CLI

```text
python -m debrid_pelis <comando>
```

| Comando | Qué hace |
| --- | --- |
| `login` | Flujo PIN o `--key` para guardar la API key. |
| `logout` | Borra la API key guardada. |
| `user` | Muestra cuenta, premium y cuotas. |
| `add FUENTE...` | Añade magnets, hashes, `.torrent` o enlaces de host. `--password` para enlaces protegidos. |
| `list` (o `ls`) | Lista trabajos con estado y progreso. |
| `get ID...` | Descarga trabajos. `--wait` espera a AllDebrid; `--all-files`, `--subs`, `--flat`, `--out`, `--timeout`. |
| `sync` | Importa magnets que ya estén en la cuenta de AllDebrid. |
| `rm ID...` | Quita del historial y borra el magnet de AllDebrid (`--keep-remote` para conservarlo). |
| `hosts [filtro]` | Lista hosts compatibles. |
| `config [--set-dir RUTA]` | Muestra rutas y cambia la carpeta de descargas. |
| `open` | Abre la carpeta de descargas. |
| `web` | Arranca la interfaz local. |

Ejemplos:

```powershell
python -m debrid_pelis add "magnet:?xt=urn:btih:..." 
python -m debrid_pelis add "https://1fichier.com/?..."
python -m debrid_pelis add "C:\ruta\pelicula.torrent"
python -m debrid_pelis list
python -m debrid_pelis get 3 --wait
python -m debrid_pelis get all --subs
python -m debrid_pelis sync
```

## Cómo funciona por dentro

```text
Cinemeta ──> ficha / IMDb ID
   │
   └──> addon Stremio (Torrentio) ──> infoHash + nombre de archivo
                                          │
                                          ▼
                                   AllDebrid magnet
                                          │
                          ┌───────────────┴───────────────┐
                          ▼                               ▼
                  enlace directo (VLC)              descarga local
```

- Los torrents se suben a AllDebrid con `magnet/upload`. AllDebrid los descarga a su nube y expone los archivos con `magnet/files`.
- Cuando el magnet está `Ready`, `link/unlock` genera una URL directa temporal.
- La app descarga esa URL con `Range` para reanudar, verifica el tamaño y conserva `.part` si se interrumpe.
- Los enlaces de host (1fichier, etc.) se validan con `link/infos` y se resuelven con `link/unlock`; si el host devuelve un enlace diferido, se consulta `link/delayed`.
- Los enlaces directos caducan: la app los regenera automáticamente si la descarga recibe 401/403/404/410.

## Configuración y rutas

En Windows:

```text
%APPDATA%\debrid-pelis\config.json
%APPDATA%\debrid-pelis\jobs.json
%APPDATA%\debrid-pelis\watchlist.json
%APPDATA%\debrid-pelis\metadata_cache.json
```

En Linux/macOS:

```text
~/.config/debrid-pelis/
```

- `config.json` guarda las API keys de AllDebrid y TMDB, las carpetas, addons y reproductor. En Linux/macOS se intenta dejar con permisos `600`.
- `jobs.json` es el historial local. No contiene API keys.
- `metadata_cache.json` cachea los emparejamientos de la biblioteca.
- `spanish_metadata.json` cachea títulos y sinopsis de Wikidata/Wikipedia.
- Las descargas van por defecto a `~/Downloads/Pelis`.

La variable `ALLDEBRID_API_KEY` tiene prioridad sobre la key de AllDebrid guardada. `TMDB_API_KEY` hace lo mismo con la de TMDB.

## Biblioteca local

La app reconoce nombres habituales de escena:

```text
The.Movie.1999.1080p.BluRay.x264.mkv
Show.Name.S01E02.1080p.mkv
Show (2019)/Season 1/S01E03.mkv
```

- Para películas busca el año y limpia etiquetas de calidad.
- Para series detecta `SxxExx` o `1x02`; si el nombre no lleva título, usa la carpeta.
- Agrupa episodios por temporada y evita samples/trailers pequeños.
- Empareja con Cinemeta para póster y sinopsis; la caché evita repetir consultas.

Si un título no aparece bien, renómbralo con `Título (Año)` o `Serie S01E02` y pulsa **Actualizar**.

## Compartirla

La app no incluye catálogo propio ni contenido: usa los addons y enlaces que configures. Para pasársela a otra persona:

1. Copia la carpeta del proyecto (sin `.venv`, sin descargas).
2. Esa persona crea su entorno, ejecuta `pip install -r requirements.txt` y guarda **su propia** API key de AllDebrid con `login`. La key de TMDB es opcional y cada usuario debe usar la suya.
3. Configura sus carpetas, addons y VLC en Ajustes.

No compartas `%APPDATA%\debrid-pelis\config.json`: contiene tus API keys. Cada usuario debe usar las suyas.

La interfaz no tiene autenticación y está pensada para `127.0.0.1`. Si algún día la expones en red, añade autenticación y HTTPS antes.

## Problemas frecuentes

**AllDebrid pide verificar el dispositivo (`AUTH_BLOCKED`)**
Revisa el correo de AllDebrid y confirma el inicio de sesión. Después vuelve a ejecutar `login` o recarga Ajustes.

**«Los torrents requieren premium»**
La cuenta no tiene premium activo. Los enlaces de algunos hosts también pueden requerirlo.

**«Ya tienes 30 magnets activos»**
AllDebrid limita los magnets simultáneos. Borra alguno con `python -m debrid_pelis rm ID` o desde la web.

**«Sin fuentes»**
El addon no devolvió resultados para ese IMDb ID/episodio. Prueba otro episodio, revisa la URL del addon o añade otro addon en Ajustes.

**«No se encontró VLC»**
El reproductor integrado no necesita VLC para HLS/MP4/MKV/AVI. Si quieres usarlo como respaldo, instala VLC o pon la ruta completa a `vlc.exe` en Ajustes; para archivos locales también puedes elegir «Reproductor del sistema».

**Un enlace de 1fichier falla**
Puede estar caído, protegido con contraseña, con límite diario o temporalmente saturado. La app muestra el código de error de AllDebrid.

**La descarga se corta**
El archivo `.part` se conserva. Vuelve a pulsar Descargar o ejecuta `get` de nuevo; se reanuda desde el byte descargado.

**Se queda en «Descargando en AllDebrid»**
No es la descarga local: AllDebrid está bajando el torrent a su nube. Si la fuente tiene 0 seeds o es muy rara, puede tardar hasta 20 minutos y fallar. Elige otra fuente con seeds o un enlace de 1fichier. **Ver** necesita que AllDebrid tenga el archivo listo; en torrents no cacheados no es instantáneo.

**La biblioteca tarda la primera vez**
Está consultando Cinemeta para los pósters. Las siguientes cargas usan la caché.

## Diseño y accesibilidad

La interfaz sigue **`DESIGN.md`** como fuente de verdad visual:

- Tokens centralizados de color, tipografía, radios, spacing y z-index en `web/static/style.css`.
- Paleta charcoal con acento champagne (`#C6A46A`), sin neones ni sombras excesivas.
- Tipografías **DM Sans** e **Inter** servidas localmente desde `web/static/fonts/` (WOFF2 variable, licencias OFL incluidas).- Hero editorial, rails de 5–7 pósters en escritorio, rejilla de 7/5/4/3/2 columnas según ancho, y layout móvil recompuesto.
- Botones de 44 px, foco visible, etiquetas de formulario, `aria-expanded` en el menú móvil y diálogo de fuentes con trampa de foco, Escape y restauración del foco.
- Intro cinematográfica una vez por sesión, entrada escalonada de secciones, deriva lenta del hero, transiciones entre páginas (View Transitions), hover editorial de pósteres, flechas en los rails, cabecera que se oculta al bajar y esqueletos de carga.
- `prefers-reduced-motion` desactiva transformaciones y animaciones no esenciales.
- Los pósters reservan su relación 2:3, se cargan con lazy-loading y tienen fallback local si la imagen falla.
- Las valoraciones se etiquetan como **IMDb** o **TMDB** según la fuente; no se inventan notas, reparto ni disponibilidad.
- Textos y cachés en **UTF-8**; la consola de Windows se configura en UTF-8 (chcp 65001) para que tildes, ñ y símbolos salgan bien.

Comprobaciones realizadas: 360, 390, 640, 768, 1024, 1280 y 1440 px sin overflow horizontal; menú móvil, intro, foco del diálogo, filtros de fuentes, flechas de rails, cabecera al hacer scroll y navegación por teclado probados con Edge headless. También se probaron TMDB (título, sinopsis, póster, temporadas y episodios en castellano) y Wikipedia/Wikidata como respaldo.

## Desarrollo y pruebas

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
node --check debrid_pelis\web\static\app.js
```

Estructura:

```text
DESIGN.md          Sistema de diseño y especificación visual
debrid_pelis/
  api.py          Cliente AllDebrid
  download.py     Descarga HTTP con Range, reintentos y cancelación
  files.py        Árbol de torrents, selección y nombres seguros
  jobs.py         Historial local
  cli.py          Comandos
  errors.py       Mensajes de error de AllDebrid
  web/
    app.py        Rutas Flask
    catalog.py    Cinemeta
    archive.py    Catálogo limpio de Palantir (Moria)
    tmdb.py       TMDB (metadatos en castellano, opcional)
    spanish.py    Wikidata/Wikipedia (títulos, sinopsis y búsqueda)
    sources.py    Addons de Stremio
    manager.py    Cola de descargas/reproducciones en segundo plano
    library.py    Escaneo y metadatos de la biblioteca
    player.py     VLC/mpv/sistema
    templates/    Vistas
    static/       CSS, JS, fuentes y favicon
palantirBD/       Opcional: catálogo Palantir, no incluido en el repo
tests/
```

## Notas

- La app no aloja, indexa ni distribuye contenido: trabaja con los enlaces, magnets y addons que el usuario configura.
- AllDebrid y los hosts tienen sus propios límites, cuotas y condiciones.
- La API v4 usada es la documentada en <https://docs.alldebrid.com/>.
- Cinemeta y Torrentio son servicios externos; si cambian o caen, la app lo mostrará en la interfaz.
