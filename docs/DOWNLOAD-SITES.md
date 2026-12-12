# Verificación de webs de descarga (diciembre 2026)

Pruebas sobre los dominios indicados y sus espejos habituales. Muchas de estas
webs rotan de dominio; si aparece uno nuevo, hay que volver a probarlo.

| Fuente | Dominio probado | Estado | 1fichier | Veredicto |
| --- | --- | --- | --- | --- |
| **DivxTotal** | `divxtotal.foo` | Vivo (DNS público; el DNS local no resuelve `.foo`) | No | Castellano, pero **solo torrent**. El botón “Descargar” decodifica al mismo `.torrent` (`Mortal-Kombat-II-CAST.mp4.torrent`). |
| Descargas2020 | `descargas2020.org/.com/.net` | SSL roto / redirección a parking | No verificable | Sin web oficial viva. |
| NewPCT1 | `pctnew.org`, `pctmix.com`, `pctreload.com`, `pctfenix.com`, `pctmix1.com`, `pctreload1.com` | Parking / “Redirecting…” / dominios en venta | No verificable | Sin web oficial viva. |
| PelisDanko | `pelisdanko.com/.net` | Redirige a `/lander` (parking) | No | Caída. |
| ZonaDescargas | `zonadescargas.net` | Redirige a `/lander` (parking) | No | Caída. |
| PelisMega | `pelismega.com` | HugeDomains (en venta) | No | Caída. |
| MegaPeliculas | `megapeliculas.com` | HugeDomains (en venta) | No | Caída. |
| TodoPelis | `todopelis.com` | HugeDomains (en venta) | No | Caída. |
| PelisGratis | `pelisgratis.org/.net/.com` | Parking / dominio en venta | No | Caída. |
| PeliculasFlv | `peliculasflv.com` | Redirección publicitaria | No | Caída. |
| Peliculas4 | `peliculas4.com/.org` | Parking / timeout / certificado inválido | No | Caída. |

## Conclusión

- La única de la lista que sigue viva es **DivxTotal**, y no ofrece 1fichier:
  entrega un `.torrent` castellano. El enlace “Descargar” pasa por
  `short-info.link`, pero al decodificarlo apunta al mismo `.torrent`.
- El resto de dominios están aparcados, en venta o redirigen a parking. No se
  han integrado para no añadir botones muertos.
- Si tienes los dominios actuales (Telegram, foros o listas de espejos), se
  pueden volver a probar y, si publican 1fichier, integrarlos como fuentes HOST.

## TubePelis (extra)

TubePelis sí está vivo y tiene una categoría **Castellano**:

- Se busca la ficha por título en `/buscar/?q=...`.
- Solo se acepta si la página declara `Español Castellano`; las fichas
  `Español Latino` se descartan.
- El reproductor Doodstream se resuelve a MP4 directo (1080p cuando la ficha lo
  indica). Bysekoze se omite porque su CDN rota a dominios que no resuelven.
- Integrado en VELORA como proveedor `TubePelis`.

## Peliculas-DVDRip (extra)

`peliculas-dvdrip.com` está vivo y tiene tag **Castellano**, pero es una web de
descarga, no de streaming:

- La ficha no tiene reproductor ni iframe: solo un botón que pasa por `xl.gl`
  (Cloudflare Turnstile) y lleva a un paste de `pastedvdrip.xyz`.
- Los pastes son accesibles directamente. En las 10 páginas del listado hay 13
  pastes castellanos; los 6 más recientes incluyen **1fichier**, el resto solo
  Mediafire, Mega (archivo), Gofile, Akirabox, Transfer.it, Filemirage y
  Buzzheavier.
- Todos los enlaces de servidor pasan por un acortador con publicidad: `uii.io`
  (captcha obligatorio) o `vplink.in` (cadena que muere en artículos SEO
  aleatorios). El formulario de `uii.io` pide captcha y no avanza en Edge
  headless; no hay forma fiable de obtener la URL final sin resolverlo.
- La pestaña “VER ONLINE” solo enlaza a un canal de Telegram. Son ripeos 720p.

**Veredicto:** no integrado. Aunque 1fichier es compatible con AllDebrid, el
enlace está detrás de captcha/publicidad y la web no ofrece reproducción directa.
Integrarlo crearía botones que no reproducen nada.
