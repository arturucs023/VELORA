# Triaje de fuentes en español (diciembre 2026)

Revisión de la lista de FMHY en español el **4 de diciembre de 2026**. El
criterio de VELORA es estricto: solo se integra una fuente si ofrece
**reproducción directa** (HLS/MP4) y audio **castellano [ESP]**, **inglés
[ENG]** o **VOSE en anime**, sin login y sin torrents. Los captchas proof-of-work (ALTCHA) se resuelven cuando la fuente es fiable. Las webs de descarga, los foros,
los torrents, eD2k, el anime Latino y el IPTV quedan fuera. El anime **VOSE**
(japonés subtitulado al español) es la única excepción, y solo en la sección
Anime.

Método: `curl_cffi` con huella de Chrome, DNS-over-HTTPS para los dominios
bloqueados por el ISP, búsqueda real de títulos, inspección de pestañas de
idioma y resolución del reproductor hasta el master HLS y un segmento.

## Resultado

- **Nuevos proveedores integrados:** **Cine Libre Online** (Blogger + YouTube,
  yt-dlp, master HLS con audio separado), **DescargasDD** (XenForo abierto,
  1fichier/Mega/MediaFire + AllDebrid), **JKAnime** (VOSE, Voe/Bysekoze),
  **PelisGO** (Cloudflare + sesión de invitado, Castellano/Voe para películas y
  series), **PelisPedia** (Torofilm + Fastream, Castellano y VOSE en anime),
  **PlayLatinSRC** (API IMDb; Supervideo/Doodstream/Mixdrop),
  **VerAnimes** (VOSE, Voe/Byse), **VerPeliculasOnline** (Cloudflare + Voe,
  solo Castellano) y **PelisForte** (Torofilm), con opciones **Castellano** de
  **Vidara** y **Okhd**.
- **Decisiones cerradas:** **Plex VOD** no se integra (el catálogo En Español es
  DRM; el subconjunto sin DRM es ENG/otros idiomas); **DoramasYT** no encaja
  (solo Sub Español/Latino y no es anime); **Cinedeantes2** no se integra como
  proveedor general (solo una sección curada de cine español tendría sentido).
- **Ya integrados y verificados:** **PlayLatinSRC** (Supervideo, Doodstream y
  Mixdrop; series solo si `tv.version=castellano`), TubePelis (Doodstream),
  Seriesgod (Vidara y Bysekoze),
  PoseidonHD2 (1fichier + online Voe/Vidara/Doodstream), Cine Libre Online
  (YouTube HLS, ESP/ENG), PelisGO (Castellano/Voe, películas y series), PelisPedia
  (Castellano/VOSE, Fastream), VerAnimes (VOSE, Voe/Byse), JKAnime
  (VOSE, Voe/Bysekoze), VerPeliculasOnline (castellano, Voe), AnimeAV1 (VOSE),
  AnimeD23 (VOSE) y los addons de torrents (Torrentio, Peerflix, Spanish
  Streams).
- **Descartados:** el resto de la lista, por idioma, modelo de descarga,
  login, Cloudflare o falta de reproductor directo.

## PlayLatinSRC (API IMDb)

`playlatinsrc.co` expone el catálogo por IMDb ID con tres versiones: Latino,
Castellano y Subtitulado. La app pide
`/movie/<imdb>?lang=castellano` o `/serial/<imdb>?lang=castellano`, extrae del
HTML el `type`, `id` y `token` del bloque
`body: JSON.stringify({...})` y hace `POST /api/embed-links` con
`{"type": type, "id": id, "token": token}`.

En películas se aceptan solo las entradas con `version=castellano`. En series
la respuesta es `type: "tv"` y hay que exigir `tv.version=castellano`; después
se busca `seasons[].season_number` y `episodes[].episode_number` y se resuelven
sus `sources`. Si la serie es latina se descarta entera.

Hosts integrados:

- **Supervideo** (`superplayer.ws`): HLS.
- **Doodstream** (`doodstream.com`): MP4.
- **Mixdrop** (`mxdrop.to`): MP4 directo (`MDCore.wurl`).
- **Dropload** (`dr0pstream.com`): se omite; su HLS queda ligado a la sesión
  del embed y el CDN devuelve 403 al proxy.

Verificado con *El Rey León* (`tt0110357`): Mixdrop 720p, Supervideo HLS y
Doodstream MP4, servidos por el proxy. *Inception* (`tt1375666`) no tiene
Castellano y devuelve 0. *Friends* (`tt0108778`) tiene `tv.version=latino` y
también devuelve 0. En la muestra de series probada no apareció ninguna con
`tv.version=castellano`, pero el filtro está implementado para cuando exista.

## DescargasDD (XenForo, sin cuenta)

`descargasdd.info` es el foro XenForo actual y **no oculta los enlaces a
invitados**. Sustituye al antiguo `descargasdd.org` (vBulletin + cookie), que
queda retirado. No hace falta cuenta, cookie ni helper de login.

Flujo:

1. `GET /search/search?keywords=<título>&o=date`. XenForo redirige a
   `/search/<id>/?q=...` y devuelve hasta 20 hilos.
2. Se parsean los enlaces `/threads/<slug>.<id>/`, se deduplican por id y se
   descartan los hilos del **Videoclub Latino** y los títulos `[Latino]`,
   `[Lat-Cas-Ing]`, `[LC]` o `[Dual]` sin confirmación. No basta con que el
   título diga `Castellano`.
3. Se leen las líneas **Audio/Idioma** del primer post: cualquier pista
   `Español Latino` descarta el hilo, aunque el título anuncie `Dual` o
   `Lat-Cas-Ing`. Solo pasan `Castellano`, `Español de España` o hilos del
   Videoclub Castellano sin pista latina. También se revisa el nombre real del
   archivo para no colar un `Latino.mkv` o `LC`.
4. Se abren hasta **siete hilos en paralelo** (los mejor puntuados) y se
   extraen **1fichier**, **Mega** y **MediaFire**. Los 1fichier van primero
   para que las partes RAR de MediaFire/Mega no consuman el cupo.
5. `AllDebrid.link_infos` valida cada enlace y devuelve el nombre y tamaño
   reales. Se descartan `.rar/.zip/.7z/.r00` y los enlaces inexistentes. La app
   entrega los válidos como `kind: link`, `downloadable: true`; AllDebrid los
   desbloquea al pulsar Ver o Descargar.

En series se exige que el archivo incluya `S01E02`, `1x02`, `T01E02` o
`Cap 2` y que coincida con la temporada/episodio pedidos. Los packs de temporada
cuyos archivos son RAR se omiten; los que publican MKV por episodio funcionan.

**Estado de verificación (datos móviles):**

- *La Odisea* (2026): 5 fuentes (2×2160p 1fichier y 1080p en 1fichier, Mega
  y MediaFire). Se descartaron el 4K `[Dual]` del Videoclub Latino (audio
  `Español Latino`) y el `[Lat-Cas-Ing]` con pista latina.
- *Spider-Man: Brand New Day* (2026): 1 fuente 2160p 1fichier del Videoclub
  Castellano; los `[Lat-Cas-Ing]`/`LC` se descartaron.
- *Caldas. El último barco* T01E02: 1 fuente 1080p, seleccionada por
  `S01E02` entre los seis episodios del hilo y con `Español de España`.
- *El Rey León* (1994): 0; el foro no tiene una ficha de esa película.

El límite de siete hilos y la prioridad 1fichier mantienen la búsqueda por
debajo del límite global de 15 s incluso cuando hay decenas de partes RAR.

### Acceso por Tor

La app puede salir por Tor con `web --tor`. Detecta el SOCKS de Tor Browser
(`9050`/`9150`) o el puerto aleatorio que abre Brave con `--tor`; también acepta
`--proxy socks5h://127.0.0.1:9150`. AllDebrid, TMDB, Cinemeta y `localhost` se
excluyen con `NO_PROXY`.

Verificado desde datos móviles con Brave Tor:

- `https://descargasdd.info/` responde **200** y `La Odisea` devuelve las **5
  fuentes castellanas** (2×2160p 1fichier y 1080p en 1fichier/Mega/MediaFire).
- El resto de proveedores accesibles por Tor respondieron en la misma búsqueda:
  PelisForte, PlayLatinSRC, Auto-Scraper, Spanish Streams, Torrentio y Peerflix.
- Un nodo de salida bloqueado por LiteSpeed devuelve `403 Forbidden`; con
  **New Tor identity** y reiniciando la app se recupera.
- **PelisGO** y **VerPeliculasOnline** fallan por Tor porque sus cookies
  `cf_clearance` están ligadas a la IP directa; siguen necesitando red directa
  y cookie renovada.

### Reproductor integrado y MKV/AVI

El botón **Ver** abre `/static/player.html` dentro de un iframe del mismo origen.
La página usa `hls.js` para HLS y `<video>` para MP4; así el reproductor queda
aislado de la lógica de la app.

Para **MKV/AVI** el navegador no sirve directamente:

1. La app arranca `ffmpeg` (binario portátil de `imageio-ffmpeg`, sin instalar
   nada aparte) y genera un HLS fMP4 temporal en `%TEMP%/velora-transcode`.
2. Si el vídeo ya es **H.264**, se copia (`-c:v copy`) y solo se convierte el
   audio a AAC cuando hace falta. Para **AVI/MPEG-4/HEVC** se transcodifica a
   H.264/AAC y se limita a 1920 px de ancho.
3. Los segmentos se sirven en `/api/transcode/<id>/...` y se limpian a las 3 h.

Verificado con muestras MKV H.264/AAC (modo `copy`) y AVI MPEG-4/MP3 (modo
`transcode`), ambas reproducidas en el reproductor. En una prueba real, el MKV
4K de *Spider-Man: Brand New Day* solicitó `init.mp4` y segmentos correctamente.

Los MKV con HEVC/10-bit requieren transcodificación de vídeo y pueden tardar
más; si el equipo no puede, quedan **Abrir en VLC** y **Descargar**.

### Acceso por Mullvad

Mullvad no requiere usar su API: la app de escritorio expone un **SOCKS5 en
`10.64.0.1:1080`** mientras está conectada. La app lo detecta con
`web --mullvad` (o `--proxy socks5h://10.64.0.1:1080`).

Ventajas frente a Tor: menor latencia, IP de salida fija por servidor y menos
CAPTCHAs/403. Si un relay está bloqueado, se cambia de servidor en la app de
Mullvad sin reiniciar VELORA, porque el proxy local sigue siendo el mismo.

AllDebrid, TMDB, Cinemeta y `localhost` se excluyen con `NO_PROXY`, igual que
con Tor. Pendiente de verificar en vivo cuando la cuenta esté activa; el
detector y el flag están cubiertos con tests.

## PelisForte (nuevo)

`https://www2.pelisforte.se/portal003/` es un portal WordPress con el tema
**Torofilm**. Cada ficha separa las opciones en **Español Latino**,
**Castellano** y **Subtitulado**, y cada idioma tiene varios servidores.

- Se busca por título normalizado (`/?s=...`), se filtra por slug y año y se
  exige una puntuación de coincidencia alta para no coger otra película.
- Solo se aceptan las opciones cuya etiqueta es exactamente **Castellano**.
- El wrapper `mp4.nu/r.php?h=...` se sigue hasta el host final.
- **Vidara** se resuelve con `POST https://vidara.to/api/stream` (HLS firmado).
- **Okhd** se resuelve desempaquetando el JWPlayer y extrayendo el master HLS.
- **Byse** (frontend con atestación de dispositivo) y **PlayMogo** se omiten:
  no hay un extractor fiable y no se muestran botones muertos.

Verificado de punta a punta:

| Título | Fuentes | Resultado |
| --- | --- | --- |
| Los imprevistos del amor (2014) | Vidara 720p + Okhd 480p | master, variante y segmento MPEG-TS por el proxy local |
| La hipótesis del amor (2026) | Okhd 1080p | master HLS por el proxy local |
| El laberinto del fauno (2006) | Solo Byse | 0 fuentes (se omite) |

En la ficha de *Los imprevistos del amor*, el modal de VELORA mostró 12
fuentes y las dos primeras eran **PelisForte · Vidara** y **PelisForte ·
Okhd**, ambas etiquetadas `ESP` y `ONLINE HLS`.

## PoseidonHD2 online

PoseidonHD2 no solo publica 1fichier: cada ficha expone `videos.spanish` con
**Voe, Doodstream, StreamWish, VidHide, Filemoon, StreamTape y Netu**. Se
resuelven de forma nativa **Voe** (ALTCHA PBKDF2 + configuración cifrada del
player), **Vidara** (API `/api/stream`) y **Doodstream** (MP4 directo). Los
demás hosts se omiten. Verificado con *Los imprevistos del amor* (Voe 720p y
Doodstream) e *Interestelar* (Doodstream), incluyendo segmento por el proxy.

## AnimeAV1 VOSE

`animeav1.com` separa cada episodio en **SUB** y **DUB**. Solo se usa **SUB**:
nunca se etiqueta como castellano ni se devuelve el doblaje latino. El
reproductor **Zilla** se convierte de `/play/<hash>` a `/m3u8/<hash>` y **Voe**
se resuelve con el mismo solver ALTCHA. Para encontrar títulos cuyo nombre en
la web es el inglés/romaji se usan los títulos alternativos de TMDB.

Verificado con *Frieren* T01E01 (Zilla + Voe 720p) y con *El viaje de Chihiro*,
*Your Name*, *El castillo ambulante* y *Mi vecino Totoro*. En la interfaz las
fuentes salen con la etiqueta **VOSE**.

## AnimeD23 VOSE

`animed23.com` publica cada episodio con tres archivos en el mismo ítem de
Archive.org: `Frieren-01.CAST.mp4` (castellano), `Frieren-01.LAT.mp4` (latino) y
`Frieren-01.mp4` (SUB). Solo se usa el archivo **base SUB**; los sufijos CAST y
LAT se descartan explícitamente.

El recorrido es: ficha `/anime/<slug>/` → episodio `/capitulo/<slug>-ep-N/` →
iframe `play.animed23.com/multiplayer/options.php` → contenedor Mytsumi →
`videoTabs` → player Mytsumi → MP4 de Archive.org. Verificado con *Frieren*
T01E01: MP4 de 296 MB, Range 206 y fuente `VOSE` en la interfaz. Las películas
que no estén en el catálogo de AnimeD23 simplemente no devuelven fuente.

## JKAnime VOSE

`jkanime.net` publica anime **Sub Español**. La búsqueda es
`/buscar/<título>` y la página del episodio expone un array `servers` con las
URLs en base64. Solo se aceptan entradas con `lang=1` (Sub Español); las
páginas o entradas latinas se descartan. Se resuelven **Voe** y **Bysekoze**;
Streamwish, Mixdrop, Mp4upload, Streamtape, Doodstream, Mega y Mediafire se
omiten.

Verificado con *Solo Leveling* T01E01 (Voe 720p y Bysekoze 720p), *Frieren*
T01E01 (Voe 720p y Bysekoze 1080p) y *Frieren* T02E01 (Voe 720p y Bysekoze
720p). **MonosChinos** se probó como alternativa VOSE, pero sus URLs de Voe y
Doodstream devuelven 404; queda descartado.

## Cine Libre Online (Blogger + YouTube)

`cinelibreonline.com` es un blog de Blogger de cine clásico y de dominio
público. Cada entrada enlaza a YouTube y, a veces, incluye una versión en
español y otra en inglés, o la película partida en dos. El buscador se resuelve
con el feed público `/feeds/posts/default?q=...&alt=json`.

La app lee el contexto de cada enlace para clasificarlo: `versión en español`
o `versión original en español` se aceptan como ESP; `versión original en
inglés` se acepta como ENG; `latino`, VOSE y otros idiomas se descartan. yt-dlp
extrae las pistas HLS de vídeo y audio por separado. Como YouTube no entrega un
MP4 con ambas, la app genera un master HLS con `#EXT-X-MEDIA` y lo sirve por el
proxy local; VLC reproduce vídeo y audio sin ffmpeg. Las fichas con varias
partes devuelven una fuente por parte.

Verificado con *La caza real del Sol* (1969, ESP 720p) y *Tarzán de las fieras*
(1933, ESP 480p). *Se divorcia él, se divorcia ella* (1973) devuelve Parte 1
(720p) y Parte 2 (1080p). *Constantino el grande* (1961) no devuelve fuente: su
versión española está bloqueada por región y la inglesa ya no está disponible.

## PelisGO (Cloudflare + invitado)

`pelisgo.online` es una SPA Next.js con Cloudflare. La cookie `cf_clearance` se
obtiene con `scripts/refresh_pelisgo_cf.js` y se guarda en
`%APPDATA%/debrid-pelis/pelisgo.json`. La API de reproducción exige además una
sesión de invitado: `POST /api/session/sync` devuelve un `sid` que se envía
como `x-session-id`.

El buscador es `/search?q=`. La ficha expone un `contentId` y
`GET /api/movies/<id>/stream` devuelve los enlaces con `language`. Solo se
aceptan los de **Castellano** y el host **Voe**; Lulustream, Filemoon, Okru,
Netu y Doo se omiten.

Para **series**, la ficha incluye las temporadas y los IDs de episodio en el
payload RSC. La app pide `GET /api/series/episode/<episode_id>/stream` y aplica
el mismo filtro **Castellano + Voe**. La mayoría de las series solo tienen
Latino, o Castellano en Filemoon/KeKi/Okru, así que no devuelven fuente.
*Arcane* T01E01 sí tiene **Voe Castellano** (720p) y se resolvió por episodio;
*Breaking Bad* y *La casa del dragón* no tienen Voe Castellano y se omiten.

Verificado con *La Odisea* (Voe Castellano 720p) y *Resident Evil: Noche cero*
(Voe Castellano 720p). *Interestelar* solo tenía Castellano en Filemoon/Netu y
no devuelve fuente.

## VerAnimes VOSE

`wwv.veranimes.net` publica anime en versiones SUB y Latino. Solo se usa la
versión **SUB**: cualquier resultado con `latino` en el título o la URL se
descarta. El buscador es `/animes?buscar=`, la ficha `/anime/<slug>` y el
episodio `/ver/<slug>-<n>`. Las opciones se cargan con `POST /process` y cada
iframe viene codificado en hexadecimal.

Se resuelven **Voe** (HLS) y **Bysekoze** (HLS con el helper Node de
Seriesgod); Filemoon, Streamwish, Mixdrop, Uqload, Mp4upload y Doodstream se
omiten para no crear botones muertos. Verificado con *Cyberpunk: Edgerunners 2*
T01E01 (Voe 720p + Byse 720p), *Boku no Hero Academia: I Am a Hero Too* (Byse
1080p) y *Frieren* T01E01/T02E01 (Voe/Byse 720p). Las fichas sin opciones
(emisión reciente) no devuelven fuente.

## VerPeliculasOnline (Cloudflare)

`verpeliculasonline.net` usa el tema DooPlay y publica cada ficha con opciones
`Español`, `Latino` y `Subtitulada`. La opción `Español` de las fichas nuevas
resuelve en **Voe**; el título del archivo confirma `[Castellano]`. Solo se usa
esa opción: `Latino` y `Subtitulada` se descartan.

El sitio está detrás de un *managed challenge* de Cloudflare (`cType:
managed`). El challenge no se resuelve por HTTP; se obtuvo una cookie
`cf_clearance` con Edge visible y se reutiliza con curl_cffi y el mismo
User-Agent. El helper `scripts/refresh_verpeliculasonline_cf.js` automatiza la
obtención y guarda la sesión en `%APPDATA%/debrid-pelis/verpeliculasonline.json`.
La cookie está ligada a la IP y al UA; si caduca, se renueva con el helper.

Verificado con *Soy leyenda* (2007): fuente `VerPeliculasOnline · Voe`, 720p,
ESP, master HLS 200 y segmento 200 por el proxy. Las fichas antiguas que usan
el loader de **HQQ** se omiten; no se muestran botones muertos.

## PelisPedia (Torofilm + Fastream)

`pelispedia.is` usa el tema **Torofilm**. Cada ficha trae opciones
`Castellano`, `Latino` y `VOSE`; solo se usa **Castellano** y, en fichas de
anime, también **VOSE**. Las series siguen el patrón
`/capitulo/<slug>-temporada-N-capitulo-M/`.

El reproductor apunta a **Fastream** (`fastream.to`). Su master HLS incluye un
token ligado al fingerprint TLS de la página que lo generó: con `requests` el
CDN devuelve 403, pero con `curl_cffi` e `impersonate="chrome"` responde 200.
Por eso el proveedor y el proxy comparten `debrid_pelis/web/fastream.py`.

Verificado con *Interstellar* (Castellano, 360p), *Altered Carbon* T01E01
(Castellano, 360p) y *Frieren* T01E01 (VOSE, 360p). El proxy sirve master,
variante y segmento con HTTP 200. No hay login ni Cloudflare.

## Candidatas descartadas

### Solo Latino

Cine24h, CompucaliTV, EntrePeliculasySeries, PelisPedia,
Cinecalidad/LaMovie, Zonaleros, Solo Latino, Hackstore2, MegaPeliculasRip,
SeiresHD, LatinoMegaHD, mirandopeliculas, Bajalo Gratis, Gatonplayseries,
Peliculas Google Drive, TodoDVDFull, Doramasflix, Asialiveaction, Doramasyt,
Series Peruanas, LatinLucha y EventosHQ. En **LaMovie** el archivo
`/audio/castellano/` anuncia castellano, pero sus fichas y reproductores
devuelven `Latino`; los anime son japonés con subtítulos latinos.
**PelisPedia.is** se integró aparte: tiene Castellano y VOSE (ver sección).
**DoramasYT** solo ofrece **Sub Español** y **Latino**; no tiene Castellano ni
inglés, y no es anime, así que el VOSE tampoco aplica. **Decisión cerrada:** no
se integra.

### Solo descarga (Mega, Mediafire, Google Drive, 1fichier, ad-gates)

Mega DVDRip (Peliculas-DVDRip), Descargatepelis, PelisEnHD, SomosMovies,
RetroCanal, CompucaliTV, Hackstore2, TodoDVDFull, ExVagos, Gun's Cave,
latabernadelcangrejo, Zinfinal y Fiuxy2. Algunas tienen 1fichier,
pero el enlace está detrás de captchas o de una cadena de acortadores; no hay
reproducción directa fiable. **DescargasDD** se integró aparte, sin cuenta, con
**1fichier, Mega y MediaFire**; ver la sección siguiente.

### Torrent y eD2k

MejorTorrent, DonTorrent, EliteTorrent, Wolfmax4k, CalidadTorrent,
PasateaTorrent, DiXvA y Hacktorrent son torrents. eMule, DivX Clásico,
RebeldeMule y exploradoresp2p son eD2k. No encajan con el modelo HLS/MP4 de la
app; los torrents castellanos ya llegan por Torrentio/Peerflix.

### Login, foro o waitlist

HDFull (login obligatorio), Cinubo (registro), Zinfinal (registro), Fiuxy2,
ExVagos, Gun's Cave y latabernadelcangrejo. No se integran sin un flujo de
cuenta y sin permiso explícito para usarla. **DescargasDD** ya no entra aquí:
su foro actual (`descargasdd.info`) es abierto y se integró sin cuenta.

### Cloudflare o conexión bloqueada

PelisEnHD, Zinfinal, Gun's Cave, relampagomovies, Shadow-Rangers,
Asialiveaction, Zonaleros, Bajalo Gratis, CalidadTorrent, Cinezo y varias
fichas de HDFull. Responden `403 Just a moment...` o resetean la conexión TLS;
no son raspables de forma estable. `verpeliculasonline` y `pelisgo.online` se
integraron aparte reutilizando una cookie `cf_clearance` obtenida con un
navegador real; ver las secciones siguientes.

### Anime

- **Descarga:** Shadow-Rangers, Daemon Anime, Japanpaw, Ivanime, DW Anime,
  AZ Anime, SphinxAnime, CrisAnime, TioDonghua y Fukou-Da. Usan Mega/Mediafire;
  SphinxAnime expone carpetas de Mega que AllDebrid rechaza con
  `LINK_HOST_NOT_SUPPORTED`.
- **Streaming sub/latino:** Latanime, TioAnime,
  InfinityAnime, mundodonghua, estrenosanime y
  animeonline. No hay pista de audio castellano verificable.
- **VerAnimes** se integró aparte como **VOSE**: solo la versión SUB,
  con Voe y Bysekoze; ver la sección siguiente.
- **JKAnime** se integró como **VOSE** (solo `lang=1`, Voe y Bysekoze).
  **MonosChinos** se descartó porque sus reproductores Voe/Doodstream
  devuelven 404.

### TV, IPTV y deportes

tele-libre, Teleonline, LaQuay TDT Channels, angulismotv, stream-xhd y
Listas-IPTV. Son canales en directo o listas IPTV, no VOD de películas/series.

### Archivos legales, documentales y cine clásico

rtvcplay, Cine.Arplay, Cinemargentino, retinalatina, CCLM, Platfo Filmo,
Naranjas de Hiroshima, DocumaniaTV, Area Documental, Tangos78rpm, Tubi Spanish,
Plex Spanish, Pluto Spanish y Vix. Son catálogos legales, geobloqueados o
archivos documentales; no garantizan castellano ni encajan en el flujo actual.
**Plex Watch** (`watch.plex.tv/es`) crea un usuario anónimo y permite pedir el
VOD sin cuenta. El catálogo tiene dos caras:

- La categoría **En Español** es DRM: HLS con FairPlay y DASH con Widevine. VLC
  no puede reproducirla.
- Fuera de esa categoría hay una parte sin DRM. En una muestra de 212 títulos,
  138 tenían HLS sin DRM; los ejemplos revisados eran audio **inglés** o
  **chino** (*Django*, *La rebelión de los simios*, *Furia oriental*, *The
  Killer*). No es una vía para castellano.

**Decisión:** no se integra Plex VOD. La parte útil para el criterio ESP es DRM
y la parte sin DRM es mayoritariamente ENG/otros idiomas. Un proveedor
“Plex ENG sin DRM” sería posible, pero añadiría token anónimo, caducidad,
anuncios y un catálogo inestable para un subconjunto que no mejora el
castellano; queda como opción futura solo si se pide expresamente.
RaroVHS, Zoowomaniacos, Cinedeantes y El Videoclub Argento son nicho de cine
clásico/argentino; se pueden reconsiderar como sección aparte.

### No aplica

Roms en Español (ROMs), Hello-Python/python-web (cursos), punkconpunk (MP3),
Tangos78rpm (discos) y VyseTV (app multiplataforma). Cine Libre Online se
integró como proveedor de YouTube; Argentine Cinema sigue fuera.

## Revisión de la lista del usuario (diciembre 2026)

| Sitio | Estado | Motivo |
| --- | --- | --- |
| Subtituladas | Descartado | Solo subtítulos; no hay audio ESP/ENG. El VOSE solo se admite en anime. |
| Gatonplayseries | Descartado | DDL por Mediafire/RAR detrás de `r2short` y contraseña; catálogo mayoritariamente Latino. |
| CompucaliTV | Descartado | Catálogo Latino. |
| TubePelis | **Implementado** | Castellano; Doodstream resuelto a MP4. |
| LaMovie | Descartado | Su catálogo online es Latino/Inglés; el Castellano aparece en descargas/torrents, no en Voe/HLS. |
| PoseidonHD2 | **Implementado** | 1fichier en castellano + Voe/Vidara/Doodstream. |
| SeriesPepito | Descartado | El dominio es ahora un blog de artículos, sin reproductores ni fichas de series. |
| DescargatePelis | Descartado | Latino; los enlaces no son HLS ni 1fichier limpios. |
| SomosMovies | Descartado | Blog pequeño sin fichas/reproductores claros. |
| LatinoMegaHD | Descartado | Catálogo Latino. Mega sí es compatible con AllDebrid. |
| Hackstore2 | Descartado | Sin buscador/reproductores utilizables; no se encontró ficha. |
| MegaPeliculasRip | Descartado | Catálogo mayoritariamente Latino; Mega no es el problema. |
| SeiresHD | Descartado | Respuesta de 20-40 s, enlaces por shortener y RAR; los ejemplos son Dual Latino/Inglés. |
| MirandoPeliculas | Descartado | Latino + `ouo.io`. |
| Mega DVDRip | Descartado | Catálogo Latino y enlaces por shortener `xl.gl`, no Mega directo. |
| JKAnime | **Implementado** | VOSE Sub Español; Voe y Bysekoze resueltos. |
| MonosChinos | Descartado | VOSE, pero sus reproductores Voe y Doodstream devuelven 404. |

AllDebrid sí soporta **1fichier, Mediafire, Mega y Mixdrop**, así que **Mega no
es un motivo de descarte**. Los sitios DDL revisados no exponen enlaces por
archivo en Castellano sin shorteners, contraseñas o paquetes RAR; por eso no se
integran como proveedores.

## Segunda pasada posible

- **HDFull**: tiene castellano y latino, pero exige login. Si se añade un flujo
  de cuenta, sería la fuente más amplia.
- **VerPeliculasUltra**: separa “Español” y “Latino”, pero sus opciones usan
  `waaw1.tv`/`hglink.to` con captcha y ofuscación; haría falta un resolvedor
  tipo navegador.
- **Cinubo**: catálogo interesante, pero registro y Cloudflare.
- **7Movies/Cinezo**: catálogos en inglés; solo tendrían sentido como fuentes
  ENG, no como castellano.
- **RaroVHS**: cine clásico español; encajaría en una sección “Cine clásico”
  con su propio criterio.
- **Cinedeantes2** (`cinedeantes2.weebly.com`): 8.452 entradas y 397 páginas
  de categoría con iframes de OK.ru. OK.ru entrega HLS 480p, pero no hay ficha
  por película ni idioma declarado y el orden del índice no coincide con los
  iframes. **Decisión:** no se integra como proveedor general; solo tendría
  sentido una sección limitada de cine español con un índice local curado, que
  queda como proyecto aparte.

## Anexo: estado técnico de las 105 entradas

`DNS` significa que el resolutor local no devolvió dirección. Varios de esos
dominios sí respondieron al resolverlos por DoH y se probaron aparte (HDFull,
7Movies, Cinezo, PelisPedia, VerPeliculasUltra, etc.).

| Sitio | Grupo | HTTP | Título / nota | Señales |
| --- | --- | --- | --- | --- |
| AZ Anime | Anime | 200 | Az-Animex - Nuestro Mundo - Más Ligero | L4 mediafire player:Embed,Filemoon,Vimeo,YouTube |
| AnimeAV1 | Anime | 200 | Ver Anime Online Gratis en HD y Sub Español - AnimeAV1 | L1 login |
| Animed23 | Anime | 200 | AnimeD23 - Lo más nuevo para Ver Anime Online Sub Español, Latino y Ca | C9 L9 |
| CrisAnime | Anime | 200 | CrisAnime - Anime x MEGA x MediaFire! | C52 L183 mediafire player:Embed |
| DW Anime | Anime | 200 | Dw-anime - Las mejores versiones del anime | C31 L127 player:Embed,YouTube |
| Daemon Anime | Anime | 200 | Daemon Anime - Descargar Anime por Mega - Mediafire, Mkv Dual Latino 1 | C46 L353 mediafire player:Embed |
| Fukou-Da! | Anime | 200 | Mega Discografías Completas \| Descargar Discografías Completas en 320k | L31 mega.nz torrent |
| InfinityAnime | Anime | 522 | infinityanime.net \| 522: Connection timed out |  |
| JKAnime | Anime | 200 | Ver Anime Online - todos los animes gratis | Integrado; VOSE Sub Español; Voe/Bysekoze |
| MonosChinos | Anime | 200 | MonosChinos - Ver Anime Online Sub Español Gratis en Full HD | Descartado; Voe/Doodstream 404 |
| LACartoons | Anime | 200 | LACartoons |  |
| Latanime | Anime | 200 | Latanime - Ver Anime Online Gratis en Español Latino y Sub Español | C67 L172 login |
| Shadow-Rangers | Anime | 403 CF | Just a moment... |  |
| TioAnime | Anime | 200 | Anime Online en HD - TioAnime | login mediafire player:YouTube |
| TioDonghua | Anime | 200 | TioDonghua - Ver Donghuas y Animes Online en HD Sub Español | L144 |
| animeonline | Anime | 403 CF | Just a moment... |  |
| estrenosanime | Anime | 200 | Ver Anime Sub en Español, Español Latino Online En HD Gratis \| Estreno | C1 L16 |
| ivanime | Anime | 200 | ivanime -¡Web #1 en Anime en Emision HD ligero y Full HD | L75 mediafire player:YouTube |
| japanpaw | Anime | 200 | Japan Paw! - Descarga Anime en BluRay! 1080p | player:Embed |
| mundodonghua | Anime | 200 | Mundo Donghua - Animación China en Español | login player:YouTube |
| sphinxanime | Anime | 200 | SphinxAnime - Descarga Anime en excelente calidad por Mega y Drive | C79 L101 player:Embed,YouTube |
| veranimes | Anime | 200 | Anime Online en HD Gratis - Anime sub español y latino - VERANIMES.NET | VOSE; Voe/Byse |
| VyseTV | App | 200 | VyseTV: Free Movies, TV Shows and Live TV in One App | torrent |
| CCLM | Archivo | 404 | Centro Cultural La Moneda \| Página no encontrada - Centro Cultural La  | player:YouTube |
| Naranjas de Hiroshima | Archivo | 200 | Naranjas de Hiroshima | C4 L11 player:Embed,Vimeo,YouTube |
| Platfo Filmo | Archivo | 200 |  |  |
| Tangos78rpm | Archivo | 200 | Rescatando originales desde sus discos de 78 R.P.M. \| El sonido tal cu | player:Embed |
| Bajalo Gratis | Descarga | 403 CF | Just a moment... |  |
| Cine24h | Descarga | 200 | CINE24H \| PELICULAS Y SERIES ONLINE GRATIS FULL HD 2025 – Cine24H es u | L50 1cloudfile/mediafire/mega.nz/transfer.it player:YouTube |
| DescargasDD | Descarga | 200 | Foro XenForo Castellano + 1fichier/Mega/MediaFire | Integrado sin cuenta en `descargasdd.info` |
| Descargatepelis | Descarga | 200 | 🥇 DescargatePelis│Peliculas y Series Gratis HD | C1 L1198 player:YouTube |
| DivX Clásico | Descarga | 200 | DivX Clásico. Para los amantes del Cine Clásico |  |
| ExVagos | Descarga | 200 | Exvagos.Org | login player:Embed |
| Fiuxy2 | Descarga | DNS |  |  |
| Gatonplayseries | Descarga | 200 | Gatonplayseries - Descarga Películas y Series Gratis en HD | C2 L246 login mediafire player:Embed |
| Gun's Cave | Descarga | 403 CF | Just a moment... |  |
| Hackstore.rs | Descarga | 200 | Hackstore2 Oficial - Descargar Películas, Animes y Series |  |
| LatinoMegaHD | Descarga | 200 | Descargar Películas y Series HD 1080p 4K Gratis \| LatinoMegaHD | C2 L977 player:Embed,YouTube |
| Mega DVDRip | Descarga | 200 | Peliculas MediaFire HD 720p Latino por Mega - Películas y Series en HD | C31 L485 mediafire player:Embed,YouTube |
| MegaPeliculasRip | Descarga | 200 | Megapeliculasrip - Descargar Películas, Animes y Series HD |  |
| Peliculas Google Drive | Descarga | 200 | Peliculas Google Drive – Peliculas 1080p Latino Google Drive 1 Link | C8 L366 |
| PelisEnHD | Descarga | 403 CF | Just a moment... |  |
| RebeldeMule | Descarga | 200 | RebeldeMule - Índice | L4 login player:Embed,Vimeo,YouTube |
| RetroCanal | Descarga | 200 | RetroCanal - Descarga series y películas retro | C40 L214 player:YouTube |
| SeiresHD | Descarga | 200 | Descargar o Ver Online \| Peliculas por Google Drive \| Latino, Castella | C6 L6 1fichier/mediafire |
| SomosMovies | Descarga | 200 | SomosMovies \| Blog de películas y series | C1 L1 |
| TodoDVDFull | Descarga | 200 | TodoDVDFull \| Descargar Peliculas en Buena Calidad - Dvd Full y Bluray | C1 L274 torrent |
| Zinfinal | Descarga | 403 CF | Just a moment... |  |
| eMule | Descarga | 200 | eMule-Project.net - Sitio Oficial de eMule. Descargas, ayudas, documen |  |
| exploradoresp2p | Descarga | 200 | Exploradores P2P - Página principal | torrent |
| latabernadelcangrejo | Descarga | 200 | La Taberna Del Cangrejo :: No nos pararán :: | L2 login |
| mirandopeliculas | Descarga | 200 | Descargar Peliculas Gratis Latino HD \| Subtituladas | L162 |
| relampagomovies | Descarga | 403 CF | Just a moment... |  |
| subtituladas.com | Descarga | 200 | Película Subtitulada Online HD Gratis | torrent player:Embed,Vimeo,YouTube |
| Cine.Arplay | Legal | 200 | Cine.ar Play |  |
| Vix | Legal | 200 | ViX: Cine y TV Gratis en Español |  |
| retinalatina | Legal | 200 | Retina Latina - Tu sitio para ver cine latinoamericano | L6 player:Embed,YouTube |
| rtvcplay | Legal | 200 | Series y contenidos online gratuitos | L1 login player:YouTube |
| 7Movies | Streaming | DNS |  |  |
| Aether | Streaming | 200 | Aether | player:Embed,YouTube |
| Area Documental | Streaming | 200 | Area Documental - Los mejores Documentales online | login |
| Asialiveaction | Streaming | 403 CF | Just a moment... |  |
| Cine Libre Online | Streaming | 200 | Cine Libre Online | Integrado; Blogger + YouTube HLS; ESP/ENG |
| CineHDPlus | Streaming | DNS |  | API PlayLatinSRC |
| PlayLatinSRC | Streaming | 200 | PlayLatinSRC - Películas y series | API IMDb; Castellano; Supervideo/Doodstream/Mixdrop |
| Cinecalidad | Streaming | 200 | CINECALIDAD OFICIAL - Películas online y Descarga Gratis en HD | C3 L9 |
| Cinedeantes | Streaming | 200 | EL CINE DE ANTES - ÍNDICE DE PELÍCULAS | No integrado; solo sección curada de cine español |
| Cinemargentino | Streaming | 200 | cinemargentino, videoteca de cine argentino | player:Vimeo |
| Cinezo | Streaming | DNS |  |  |
| Cinubo | Streaming | DNS |  |  |
| CompucaliTV | Streaming | 200 | CompucaliTV - Ocio y Entretenimiento - Peliculas 4K/1080p/720p/DvDRip | L365 |
| DocumaniaTV | Streaming | 200 | Ver documentales y series documentales online \| DocumaniaTV | login |
| Doramasflix | Streaming | 200 | Doramasflix 🥇 Ver Doramas y Películas Online Sub Español Gratis HD Com | C12 L45 login player:Filemoon,Mixdrop,StreamWish,Streamtape |
| Doramasyt | Streaming | 200 | Ver Doramas Online Gratis en HD - Sub Español y Latino | Descartado; solo Sub Español/Latino |
| El Videoclub Argento | Streaming | 200 | El videoclub argento | C14 L34 torrent player:OK.ru,Vimeo,YouTube |
| EntrePeliculasySeries | Streaming | DNS |  |  |
| EventosHQ | Streaming | 200 | Ver WWE Crown Jewel 2026 en vivo en Español Latino | L44 player:Embed |
| HDFull | Streaming | DNS |  |  |
| LaMovie | Streaming | 200 | LaMovie - Películas, Series y Animes Online en HD Gratis | C2 L2 player:Embed,Vimeo,Vimeos,YouTube |
| LatinLucha | Streaming | 200 | Ver WWE Survivor Series WarGames 2026 En Vivo En Español Online - LATI | player:Embed,YouTube |
| PelisForte | Streaming | DNS |  |  |
| PelisPedia | Streaming | DNS |  |  |
| PelisPedia.is | Streaming | 200 | PELISPEDIA - Estrenos de Series Online y Peliculas HD | Torofilm; Castellano/VOSE; Fastream |
| Pelisgo | Streaming | 200 | PelisGO - Películas y Series Online en HD | CF + invitado; Voe Castellano (películas y series) |
| RaroVHS | Streaming | 200 | RaroVHS \| Cine Bizarro, Archivo De Películas, Televisión Y Cultura VHS | L2 login player:Embed,YouTube |
| Series Peruanas | Streaming | 200 | Series Peruanas - Las mejores series de Perú, Estrenos de series perua | player:Embed,YouTube |
| Solo Latino | Streaming | 200 | Ver películas y series completas en español Latino gratis — SoloLatino | L668 login |
| Tubepelis | Streaming | 200 | TubePelis - Ver Películas Online Gratis en Español Latino y HD | C7 L12 |
| VerPeliculasUltra | Streaming | DNS |  |  |
| Zonaleros | Streaming | 403 CF | Just a moment... |  |
| Zoowomaniacos | Streaming | 200 | Zoowomanicacos-home | login |
| detodopeliculas | Streaming | 200 | DeTodoPelículas - Películas y Series Online Gratis en Español Latino H | L9 torrent player:Vidara,YouTube |
| fuegocine | Streaming | 200 | Fuego Cine 2.0 | L1 login |
| hackstore2 | Streaming | 200 | Hackstore2 Oficial - Descargar Películas, Animes y Series |  |
| verpeliculasonline | Streaming | 200 | Ver Peliculas Online - Películas y Series en HD | CF managed; Voe |
| Akiba-kei | Torrent | 200 | Akiba-kei no Fansub — Anime de fans y para fans | login torrent |
| CalidadTorrent | Torrent | 403 CF | Just a moment... | torrent |
| DiXvA | Torrent | 200 | Descargar Torrent Gratis | C254 L205 login torrent player:YouTube |
| DonTorrent | Torrent | DNS |  |  |
| EliteTorrent | Torrent | 200 |  | C110 L53 torrent |
| Hacktorrent | Torrent | 200 | Hacktorrent \| Descargar Películas, Series y Animes HD Gratis | torrent player:Embed,Vimeo,YouTube |
| MejorTorrent | Torrent | DNS |  |  |
| PasateaTorrent | Torrent | DNS |  |  |
| Unionfansub | Torrent | 200 | Unión Fansub: Descarga Calidad | C2 login torrent |
| Wolfmax4k | Torrent | DNS |  |  |
| Teleonline | TV/IPTV | 200 | Teleonline — Televisión del mundo en directo, canales gratis | player:YouTube |
| tele-libre | TV/IPTV | 200 | LaTele Libre \| Canales de TV online en vivo | L1 |
