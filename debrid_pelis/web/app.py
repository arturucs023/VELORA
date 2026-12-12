"""Aplicación web local con estética de centro multimedia."""

from __future__ import annotations

import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from .. import __version__, ui
from ..api import AllDebrid, AllDebridError
from ..config import (
    CONFIG_PATH,
    JOBS_PATH,
    api_key,
    api_key_source,
    download_dir,
    library_dirs,
    load_config,
    player_settings,
    save_config,
    stremio_addons,
    tmdb_api_key,
    tmdb_api_key_source,
)
from ..download import DownloadError
from ..errors import describe_error
from . import library as library_mod
from .archive import Archive, ArchiveError
from .catalog import CatalogError, Cinemeta
from .cinelibre import (
    CineLibreError,
    master_playlist as cinelibre_master_playlist,
    sources_for as cinelibre_sources,
    stream_info as cinelibre_stream_info,
)
from .collections import COLLECTIONS, get_collection
from .descargasdd import (
    DescargasDDError,
    sources_for as descargasdd_sources,
)
from .hls import HlsProxyError, encode_url, proxy_response as hls_proxy_response
from .playlatinsrc import (
    PlayLatinError,
    movie_sources as playlatin_movie_sources,
    series_sources as playlatin_series_sources,
)
from .tubepelis import TubePelisError, movie_sources as tubepelis_movie_sources
from .pelisforte import PelisForteError, movie_sources as pelisforte_movie_sources
from .animeav1 import AnimeAV1Error, sources_for as animeav1_sources
from .animed23 import AnimeD23Error, sources_for as animed23_sources
from .jkanime import JKAnimeError, sources_for as jkanime_sources
from .pelisgo import PelisGoError, sources_for as pelisgo_sources
from .pelisppedia import PelisPediaError, sources_for as pelisppedia_sources
from .veranimes import VerAnimesError, sources_for as veranimes_sources
from .verpeliculasonline import (
    VerPeliculasError,
    sources_for as verpeliculasonline_sources,
)
from .poseidon import PoseidonHD, PoseidonError
from .seriesgod import SeriesGod, SeriesGodError
from .sources import EXHAUSTIVE_ADDONS
from .stream_proxy import (
    PLAYLIST_TYPE,
    StreamProxyError,
    local_url as proxy_local_url,
    proxy_response,
    register,
)
from .transcode import (
    TranscodeError,
    file_path as transcode_file_path,
    start as transcode_start,
    stop as transcode_stop,
)
from .watchlist import STATUSES, Watchlist, WatchlistError
from .manager import DownloadManager
from .player import PlayerError, describe_player, play
from .sources import SourcesError, fetch_sources
from .spanish import SpanishMetadata
from .tmdb import TMDB, TMDBError


_sources_cache: dict[
    tuple[Any, ...],
    tuple[float, tuple[list[dict[str, Any]], list[dict[str, str]], int, bool]],
] = {}
_sources_lock = threading.Lock()

PHASE_LABELS = {
    "preparando": "Preparando",
    "alldebrid": "AllDebrid",
    "descargando": "Descargando",
    "completado": "Completado",
    "error": "Error",
    "cancelado": "Cancelado",
    "listo": "Listo",
    "sin_estado": "Sin estado",
    "reproduciendo": "Reproduciendo",
}

GENRE_LABELS = {
    "Action": "Acción",
    "Adventure": "Aventura",
    "Animation": "Animación",
    "Biography": "Biografía",
    "Comedy": "Comedia",
    "Crime": "Crimen",
    "Documentary": "Documental",
    "Drama": "Drama",
    "Family": "Familia",
    "Fantasy": "Fantasía",
    "History": "Historia",
    "Horror": "Terror",
    "Mystery": "Misterio",
    "Romance": "Romance",
    "Sci-Fi": "Ciencia ficción",
    "Sci-Fi & Fantasy": "Ciencia ficción y fantasía",
    "Action & Adventure": "Acción y aventura",
    "War & Politics": "Guerra y política",
    "TV Movie": "Película de televisión",
    "Kids": "Infantil",
    "News": "Noticias",
    "Reality": "Reality show",
    "Talk": "Talk show",
    "Soap": "Telenovela",
    "Music": "Música",
    "Sport": "Deporte",
    "Thriller": "Suspense",
    "War": "Guerra",
    "Western": "Western",
}

RELATED_GENRE_KEYS = {
    "Ciencia ficción y fantasía": "Sci-Fi",
    "Acción y aventura": "Action",
    "Guerra y política": "War",
    "Película de televisión": "Drama",
    "Telenovela": "Drama",
    "Reality show": "Reality-TV",
    "Talk show": "Talk-Show",
    "Infantil": "Family",
    "Música": "Music",
}


def _phase_label(phase: str) -> str:
    return PHASE_LABELS.get(str(phase), str(phase))


def _genres_text(genres: Any) -> str:
    if isinstance(genres, str):
        genres = [genres]
    return " · ".join(
        GENRE_LABELS.get(str(genre), str(genre)) for genre in (genres or []) if genre
    )


def _is_older_title(card: dict[str, Any], limit: int = 2005) -> bool:
    try:
        year = int(str(card.get("year") or "")[:4])
    except (TypeError, ValueError):
        return False
    return 1900 <= year <= limit


def _apply_spanish_meta(
    meta: dict[str, Any], imdb_id: str, spanish: SpanishMetadata
) -> dict[str, Any]:
    info = spanish.lookup(imdb_id)
    if not info:
        meta.setdefault("metadata_source", "Cinemeta")
        return meta
    original_name = str(meta.get("name") or "")
    title = str(info.get("title") or "").strip()
    if title:
        meta["name"] = title
    if original_name and original_name != meta.get("name"):
        meta["original_name"] = original_name
    else:
        meta.pop("original_name", None)
    description = str(info.get("description") or "").strip()
    if description:
        meta["description"] = description
        meta["description_source"] = info.get("source") or "Wikipedia en español"
        if info.get("url"):
            meta["description_url"] = info["url"]
        meta["metadata_source"] = info.get("source") or "Wikipedia en español"
    else:
        meta["metadata_source"] = "Wikidata"
    return meta


def _localize_cards(
    cards: list[dict[str, Any]], spanish: SpanishMetadata
) -> list[dict[str, Any]]:
    ids = [
        str(card.get("id") or "")
        for card in cards
        if str(card.get("id") or "").startswith("tt")
    ]
    labels = spanish.localize_titles(ids)
    if not labels:
        return cards
    for card in cards:
        label = labels.get(str(card.get("id") or ""))
        if label and label != card.get("name"):
            card["original_name"] = card.get("name")
            card["name"] = label
            card["metadata_source"] = "Wikidata"
    return cards


def _merge_search_cards(
    spanish_cards: list[dict[str, Any]],
    cinemeta_cards: list[dict[str, Any]],
    kind: str,
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for card in spanish_cards:
        if kind in ("movie", "series") and card.get("type") != kind:
            continue
        merged[str(card.get("id"))] = dict(card)
    for card in cinemeta_cards:
        if kind in ("movie", "series") and card.get("type") != kind:
            continue
        key = str(card.get("id"))
        existing = merged.get(key)
        if existing is None:
            merged[key] = dict(card)
            continue
        for field in ("poster", "background", "releaseInfo", "year", "rating", "description"):
            if not existing.get(field) and card.get(field):
                existing[field] = card[field]
    return list(merged.values())


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _kind_label(kind: str) -> str:
    return "Película" if kind == "movie" else "Serie"


def _local_episodes(item: library_mod.LibraryItem | None) -> dict[str, library_mod.MediaFile]:
    if item is None or item.kind != "series":
        return {}
    result = {}
    for season, episodes in item.seasons.items():
        for media in episodes:
            if media.season is not None and media.episode is not None:
                result[f"{media.season}-{media.episode}"] = media
    return result


def _group_cinemeta_seasons(meta: dict[str, Any]) -> dict[int, list[dict[str, Any]]]:
    seasons: dict[int, list[dict[str, Any]]] = {}
    videos = [video for video in meta.get("videos", []) if video.get("season", 0) >= 1]
    if not videos:
        videos = list(meta.get("videos", []))
    for video in videos:
        try:
            season = int(video["season"])
        except (KeyError, TypeError, ValueError):
            continue
        seasons.setdefault(season, []).append(video)
    for episodes in seasons.values():
        episodes.sort(key=lambda video: video.get("episode") or 0)
    return dict(sorted(seasons.items()))


def _allowed_path(raw: str) -> Path:
    path = Path(raw).expanduser().resolve()
    for root in library_dirs():
        try:
            resolved_root = Path(root).expanduser().resolve()
        except OSError:
            continue
        try:
            path.relative_to(resolved_root)
        except ValueError:
            continue
        if path.is_file():
            return path
    raise ValueError("Ese archivo no está dentro de las carpetas de la biblioteca")


def _settings_context(error: str | None = None) -> dict[str, Any]:
    config = load_config()
    account = None
    account_error = None
    if api_key():
        try:
            account = AllDebrid(api_key()).user()
        except AllDebridError as exc:
            account_error = str(exc)
    return {
        "error": error,
        "config": config,
        "download_dir": str(download_dir()),
        "library_dirs_text": "\n".join(str(item) for item in library_dirs()),
        "addons_text": "\n".join(stremio_addons()),
        "player": player_settings(),
        "player_description": describe_player(player_settings()),
        "api_key_source": api_key_source(),
        "tmdb_key_source": tmdb_api_key_source(),
        "account": account,
        "account_error": account_error,
        "config_path": str(CONFIG_PATH),
        "jobs_path": str(JOBS_PATH),
        "version": __version__,
    }


def create_app(forced_tmdb: TMDB | None = None) -> Flask:
    app = Flask(__name__)
    app.config["JSON_AS_ASCII"] = False
    try:
        app.json.ensure_ascii = False
    except AttributeError:
        pass
    app.jinja_env.filters["human_size"] = ui.human_size
    app.jinja_env.filters["timestamp"] = ui.timestamp
    app.jinja_env.filters["phase_label"] = _phase_label
    app.jinja_env.filters["genres_text"] = _genres_text
    app.jinja_env.globals["kind_label"] = _kind_label
    app.jinja_env.globals["app_version"] = __version__

    catalog_client = Cinemeta()
    spanish_client = SpanishMetadata()
    archive_client = Archive()
    seriesgod_client = SeriesGod()
    poseidon_client = PoseidonHD()
    watchlist_client = Watchlist()
    tmdb_clients: dict[str, TMDB] = {}
    tmdb_lock = threading.Lock()

    def get_tmdb() -> TMDB | None:
        if forced_tmdb is not None:
            return forced_tmdb
        key = tmdb_api_key()
        if not key:
            return None
        with tmdb_lock:
            client = tmdb_clients.get(key)
            if client is None:
                client = TMDB(key)
                tmdb_clients[key] = client
            return client

    manager = DownloadManager()

    def load_hero_slide(
        card: dict[str, Any], tmdb: TMDB | None, used_tmdb: bool
    ) -> dict[str, Any]:
        meta = card
        source_id = ""
        if used_tmdb and tmdb is not None and card.get("tmdb_id"):
            try:
                meta = tmdb.details("movie", int(card["tmdb_id"]))
                source_id = str(meta.get("imdb_id") or "")
            except (TMDBError, TypeError, ValueError):
                meta = card
        else:
            try:
                fetched = catalog_client.meta("movie", str(card.get("id") or ""))
            except CatalogError:
                fetched = None
            if fetched:
                _apply_spanish_meta(fetched, str(card.get("id") or ""), spanish_client)
                meta = fetched
            source_id = str(card.get("id") or "")
        return {"card": card, "meta": meta, "source_id": source_id}

    def build_hero_slides(
        tmdb: TMDB | None,
        used_tmdb: bool,
        base_pool: list[dict[str, Any]] | None = None,
        exclude: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        pool: list[dict[str, Any]] = list(base_pool or [])
        if tmdb is not None:
            for category in ("popular", "top_rated"):
                try:
                    items, pages = tmdb.catalog("movie", category)
                    pool.extend(items)
                    page = random.randint(1, max(1, min(int(pages), 500)))
                    if page > 1:
                        extra, _ = tmdb.catalog("movie", category, page=page)
                        pool.extend(extra)
                except (TMDBError, TypeError, ValueError):
                    pass
            try:
                pool.extend(tmdb.catalog("movie", "classic_1975")[0])
            except (TMDBError, TypeError, ValueError):
                pass
        else:
            for category in ("top", "imdbRating"):
                try:
                    pool.extend(catalog_client.catalog("movie", category))
                except CatalogError:
                    pass
        if not pool:
            try:
                pool.extend(catalog_client.catalog("movie", "top"))
            except CatalogError:
                pass

        seen: set[str] = set()
        candidates: list[dict[str, Any]] = []
        for card in pool:
            card_id = str(card.get("id") or "")
            if not card_id or card_id in seen:
                continue
            if not (card.get("background") or card.get("poster")):
                continue
            seen.add(card_id)
            candidates.append(card)

        excluded = exclude or set()
        fresh = [card for card in candidates if str(card.get("id")) not in excluded]
        if len(fresh) < 6:
            fresh = candidates
        chosen = random.sample(fresh, min(6, len(fresh)))
        if not chosen:
            return []
        with ThreadPoolExecutor(max_workers=min(6, len(chosen))) as pool_exec:
            return list(
                pool_exec.map(
                    lambda card: load_hero_slide(card, tmdb, used_tmdb),
                    chosen,
                )
            )

    @app.context_processor
    def inject_metadata_credit():
        return {
            "metadata_credit": "TMDB"
            if tmdb_api_key() or forced_tmdb is not None
            else "Cinemeta · Wikidata"
        }

    @app.get("/")
    def home():
        movies: list[dict[str, Any]] = []
        series: list[dict[str, Any]] = []
        acclaimed_movies: list[dict[str, Any]] = []
        acclaimed_series: list[dict[str, Any]] = []
        classic_movies: list[dict[str, Any]] = []
        error = None
        tmdb = get_tmdb()
        used_tmdb = False
        popular_pages = 1
        acclaimed_pages = 1

        if tmdb is not None:
            try:
                popular_movies, popular_pages = tmdb.catalog("movie", "popular")
                movies = popular_movies[:14]
                series = tmdb.catalog("series", "popular")[0][:14]
                top_movies, acclaimed_pages = tmdb.catalog("movie", "top_rated")
                acclaimed_movies = top_movies[:14]
                acclaimed_series = tmdb.catalog("series", "top_rated")[0][:14]
                classic_movies = tmdb.catalog("movie", "classic_1975")[0][:14]
                used_tmdb = bool(movies or series or acclaimed_movies or acclaimed_series)
            except TMDBError:
                used_tmdb = False

        if not used_tmdb:
            try:
                movies = catalog_client.catalog("movie", "top")[:14]
            except CatalogError as exc:
                error = str(exc)
            try:
                series = catalog_client.catalog("series", "top")[:14]
            except CatalogError as exc:
                error = error or str(exc)
            try:
                acclaimed_movies = catalog_client.catalog("movie", "imdbRating")[:14]
            except CatalogError:
                acclaimed_movies = []
            try:
                acclaimed_series = catalog_client.catalog("series", "imdbRating")[:14]
            except CatalogError:
                acclaimed_series = []
            try:
                classic_movies = catalog_client.catalog(
                    "movie", "year", extra="genre=1975"
                )[:14]
            except CatalogError:
                classic_movies = []
            all_cards = (
                movies
                + series
                + acclaimed_movies
                + acclaimed_series
                + classic_movies
            )
            _localize_cards(all_cards, spanish_client)

        snapshot = manager.snapshot()
        active = [job for job in snapshot["jobs"] if job["active"]][:5]
        archive_count = archive_client.count()
        hidden_gems: list[dict[str, Any]] = []
        if tmdb is not None:
            try:
                hidden_gems, _ = tmdb.discover(
                    "movie",
                    {
                        "sort_by": "vote_average.desc",
                        "vote_count.gte": 300,
                        "vote_count.lte": 1800,
                        "vote_average.gte": 7.3,
                        "vote_average.lte": 8.6,
                        "with_runtime.lte": 150,
                    },
                )
                hidden_gems = hidden_gems[:14]
            except TMDBError:
                hidden_gems = []

        anime_series: list[dict[str, Any]] = []
        if tmdb is not None:
            try:
                anime_series, _ = tmdb.discover(
                    "series",
                    {
                        "with_genres": "16",
                        "with_original_language": "ja",
                        "sort_by": "popularity.desc",
                    },
                )
                anime_series = anime_series[:14]
            except TMDBError:
                anime_series = []

        hero_slides = build_hero_slides(
            tmdb,
            used_tmdb,
            base_pool=[*movies, *acclaimed_movies, *classic_movies],
        )
        return render_template(
            "home.html",
            movies=movies,
            series=series,
            acclaimed_movies=acclaimed_movies,
            acclaimed_series=acclaimed_series,
            classic_movies=classic_movies,
            hero_slides=hero_slides,
            archive_count=archive_count,
            error=error,
            active=active,
            hidden_gems=hidden_gems,
            anime_series=anime_series,
            editorial_collections=COLLECTIONS[:4],
        )

    @app.get("/api/hero")
    def api_hero():
        exclude = {
            part.strip()
            for part in (request.args.get("exclude") or "").split(",")
            if part.strip()
        }
        tmdb = get_tmdb()
        slides = build_hero_slides(
            tmdb, tmdb is not None, exclude=exclude
        )
        return render_template("_hero.html", hero_slides=slides)

    @app.get("/search")
    def search():
        query = (request.args.get("q") or "").strip()
        kind = request.args.get("type") or "all"
        if kind not in ("all", "movie", "series"):
            kind = "all"

        def int_arg(name: str) -> int | None:
            raw = (request.args.get(name) or "").strip()
            if not raw:
                return None
            try:
                return int(raw)
            except ValueError:
                return None

        def float_arg(name: str) -> float | None:
            raw = (request.args.get(name) or "").strip().replace(",", ".")
            if not raw:
                return None
            try:
                return float(raw)
            except ValueError:
                return None

        filters = {
            "year_from": int_arg("year_from"),
            "year_to": int_arg("year_to"),
            "genre": (request.args.get("genre") or "").strip(),
            "language": (request.args.get("language") or "").strip(),
            "min_rating": float_arg("min_rating"),
            "max_runtime": int_arg("max_runtime"),
            "sort": (request.args.get("sort") or "popularity").strip(),
        }
        if filters["sort"] not in ("popularity", "rating", "recent", "oldest"):
            filters["sort"] = "popularity"
        has_filters = any(
            (
                filters["year_from"] is not None,
                filters["year_to"] is not None,
                bool(filters["genre"]),
                bool(filters["language"]),
                filters["min_rating"] is not None,
                filters["max_runtime"] is not None,
                filters["sort"] != "popularity",
            )
        )

        results: list[dict[str, Any]] = []
        error = None
        metadata_source = "Cinemeta · Wikidata"
        genre_options: list[str] = []
        page = max(int_arg("page") or 1, 1)
        total_pages: int | None = None
        tmdb = get_tmdb()
        movie_genres: dict[str, int] = {}
        series_genres: dict[str, int] = {}

        if tmdb is not None:
            try:
                movie_genres = tmdb.genres("movie")
                series_genres = tmdb.genres("series")
                genre_options = sorted(
                    set(movie_genres) | set(series_genres), key=str.casefold
                )
            except TMDBError:
                genre_options = []

            def genre_id_for(item_kind: str) -> int | None:
                mapping = movie_genres if item_kind == "movie" else series_genres
                return mapping.get(filters["genre"]) if filters["genre"] else None

            def matches_card(card: dict[str, Any], item_kind: str) -> bool:
                year = int(str(card.get("year") or "0")[:4] or 0)
                if filters["year_from"] and year and year < filters["year_from"]:
                    return False
                if filters["year_to"] and year and year > filters["year_to"]:
                    return False
                if filters["min_rating"] is not None:
                    try:
                        if float(card.get("rating") or 0) < filters["min_rating"]:
                            return False
                    except ValueError:
                        return False
                if filters["language"] and card.get("original_language") != filters["language"]:
                    return False
                wanted_genre = genre_id_for(item_kind)
                if filters["genre"] and wanted_genre is None:
                    return False
                if wanted_genre is not None and wanted_genre not in (card.get("genre_ids") or []):
                    return False
                return True

            try:
                if query:
                    results = tmdb.search(query, kind)
                    if has_filters:
                        results = [
                            card
                            for card in results
                            if matches_card(card, card.get("type", "movie"))
                        ]
                        if filters["sort"] == "rating":
                            results.sort(
                                key=lambda card: float(card.get("rating") or 0),
                                reverse=True,
                            )
                        elif filters["sort"] in ("recent", "oldest"):
                            results.sort(
                                key=lambda card: str(card.get("year") or ""),
                                reverse=filters["sort"] == "recent",
                            )
                        else:
                            results.sort(
                                key=lambda card: float(card.get("popularity") or 0),
                                reverse=True,
                            )
                    if results:
                        metadata_source = "TMDB · filtros" if has_filters else "TMDB"
                elif has_filters:
                    kinds = ("movie", "series") if kind == "all" else (kind,)
                    sort_map = {
                        "popularity": "popularity.desc",
                        "rating": "vote_average.desc",
                        "recent": "primary_release_date.desc",
                        "oldest": "primary_release_date.asc",
                    }
                    for item_kind in kinds:
                        params: dict[str, Any] = {
                            "sort_by": (
                                sort_map[filters["sort"]]
                                if item_kind == "movie"
                                else sort_map[filters["sort"]].replace(
                                    "primary_release_date", "first_air_date"
                                )
                            ),
                            "vote_count.gte": 30,
                            "include_adult": "false",
                        }
                        if filters["year_from"]:
                            key = (
                                "primary_release_date.gte"
                                if item_kind == "movie"
                                else "first_air_date.gte"
                            )
                            params[key] = f"{filters['year_from']:04d}-01-01"
                        if filters["year_to"]:
                            key = (
                                "primary_release_date.lte"
                                if item_kind == "movie"
                                else "first_air_date.lte"
                            )
                            params[key] = f"{filters['year_to']:04d}-12-31"
                        if filters["min_rating"] is not None:
                            params["vote_average.gte"] = filters["min_rating"]
                        if filters["language"]:
                            params["with_original_language"] = filters["language"]
                        wanted_genre = genre_id_for(item_kind)
                        if filters["genre"] and wanted_genre is None:
                            continue
                        if wanted_genre is not None:
                            params["with_genres"] = wanted_genre
                        if filters["max_runtime"] and item_kind == "movie":
                            params["with_runtime.lte"] = filters["max_runtime"]
                        try:
                            found, pages = tmdb.discover(
                                item_kind, params, page if kind != "all" else 1
                            )
                        except TMDBError:
                            found, pages = [], 1
                        results.extend(found)
                        if kind != "all":
                            total_pages = pages
                    results.sort(
                        key=lambda card: (
                            float(card.get("rating") or 0)
                            if filters["sort"] == "rating"
                            else float(card.get("popularity") or 0)
                        ),
                        reverse=filters["sort"] != "oldest",
                    )
                    metadata_source = "TMDB · filtros"
            except TMDBError:
                results = []

        if not results and query and not has_filters:
            cinemeta_results: list[dict[str, Any]] = []
            try:
                if kind in ("all", "movie"):
                    cinemeta_results.extend(catalog_client.search(query, "movie"))
                if kind in ("all", "series"):
                    cinemeta_results.extend(catalog_client.search(query, "series"))
            except CatalogError as exc:
                error = str(exc)
            try:
                spanish_results = spanish_client.search(query, kind)
            except Exception:  # noqa: BLE001 - Wikidata es best-effort
                spanish_results = []
            results = _merge_search_cards(spanish_results, cinemeta_results, kind)
            _localize_cards(results, spanish_client)

        active_filters = []
        if filters["year_from"] or filters["year_to"]:
            active_filters.append(
                f"Año: {filters['year_from'] or '…'}–{filters['year_to'] or '…'}"
            )
        if filters["genre"]:
            active_filters.append(f"Género: {filters['genre']}")
        if filters["language"]:
            language_names = {
                "es": "Español",
                "en": "Inglés",
                "fr": "Francés",
                "it": "Italiano",
                "de": "Alemán",
                "ja": "Japonés",
                "ko": "Coreano",
            }
            active_filters.append(
                f"Idioma: {language_names.get(filters['language'], filters['language'])}"
            )
        if filters["min_rating"] is not None:
            active_filters.append(f"Nota ≥ {filters['min_rating']:g}")
        if filters["max_runtime"]:
            active_filters.append(f"Duración ≤ {filters['max_runtime']} min")
        if filters["sort"] != "popularity":
            sort_names = {
                "rating": "Mejor valoradas",
                "recent": "Más recientes",
                "oldest": "Más antiguas",
            }
            active_filters.append(f"Orden: {sort_names.get(filters['sort'], filters['sort'])}")

        return render_template(
            "search.html",
            query=query,
            kind=kind,
            results=results,
            error=error,
            metadata_source=metadata_source,
            filters=filters,
            genre_options=genre_options,
            has_filters=has_filters,
            active_filters=active_filters,
            page=page,
            total_pages=total_pages,
            prev_page=page - 1 if page > 1 and total_pages else None,
            next_page=page + 1 if total_pages and page < total_pages else None,
            has_tmdb=tmdb is not None,
        )

    @app.get("/catalog/<kind>/<catalog_id>")
    def catalog_page(kind: str, catalog_id: str):
        labels = {
            ("movie", "top"): (
                "Películas populares",
                "Una selección de películas populares del catálogo.",
            ),
            ("series", "top"): (
                "Series populares",
                "Series populares del catálogo.",
            ),
            ("movie", "imdbRating"): (
                "Películas mejor valoradas",
                "Títulos con mejor valoración del catálogo.",
            ),
            ("series", "imdbRating"): (
                "Series mejor valoradas",
                "Series con mejor valoración del catálogo.",
            ),
        }
        if (kind, catalog_id) not in labels:
            abort(404)
        title, lede = labels[(kind, catalog_id)]
        try:
            page = max(int(request.args.get("page", 1)), 1)
        except (TypeError, ValueError):
            page = 1

        items: list[dict[str, Any]] = []
        error = None
        total_pages: int | None = None
        used_tmdb = False
        tmdb = get_tmdb()
        if tmdb is not None:
            category = "top_rated" if catalog_id == "imdbRating" else "popular"
            try:
                items, total_pages = tmdb.catalog(kind, category, page)
                used_tmdb = True
            except TMDBError:
                used_tmdb = False
        if not used_tmdb:
            skip = (page - 1) * 50
            try:
                extra = f"skip={skip}" if skip else ""
                items = catalog_client.catalog(kind, catalog_id, extra=extra)[:50]
                _localize_cards(items, spanish_client)
                total_pages = None
            except CatalogError as exc:
                error = str(exc)

        has_more = bool(items) and (
            (used_tmdb and total_pages is not None and page < total_pages)
            or (not used_tmdb and len(items) >= 50)
        )
        return render_template(
            "catalog.html",
            kind=kind,
            catalog_id=catalog_id,
            title=title,
            lede=lede,
            items=items,
            error=error,
            page=page,
            has_more=has_more,
            prev_page=page - 1 if page > 1 else None,
            next_page=page + 1 if has_more else None,
            total_pages=total_pages,
        )

    @app.get("/anime")
    def anime_page():
        kind = request.args.get("tipo") or "movie"
        if kind not in ("movie", "series"):
            kind = "movie"
        sort = request.args.get("sort") or "popular"
        if sort not in ("popular", "top", "recent"):
            sort = "popular"
        try:
            page = max(int(request.args.get("page", 1)), 1)
        except (TypeError, ValueError):
            page = 1

        params: dict[str, Any] = {
            "with_genres": "16",
            "with_original_language": "ja",
        }
        if sort == "top":
            params["sort_by"] = "vote_average.desc"
            params["vote_count.gte"] = 100 if kind == "movie" else 50
        elif sort == "recent":
            params["sort_by"] = (
                "primary_release_date.desc"
                if kind == "movie"
                else "first_air_date.desc"
            )
            params["vote_count.gte"] = 5
        else:
            params["sort_by"] = "popularity.desc"

        tmdb = get_tmdb()
        items: list[dict[str, Any]] = []
        total_pages: int | None = None
        error = None
        if tmdb is None:
            error = (
                "El catálogo Anime necesita una API key de TMDB. "
                "Configúrala en Ajustes para cargar películas y series."
            )
        else:
            try:
                items, total_pages = tmdb.discover(kind, params, page)
            except TMDBError as exc:
                error = str(exc)

        if total_pages is not None:
            total_pages = max(1, min(int(total_pages), 500))
        return render_template(
            "anime.html",
            kind=kind,
            sort=sort,
            items=items,
            error=error,
            page=page,
            total_pages=total_pages,
            prev_page=page - 1 if page > 1 else None,
            next_page=page + 1 if total_pages and page < total_pages else None,
        )

    @app.get("/collections")
    def collections_page():
        return render_template(
            "collections.html",
            collections=COLLECTIONS,
            has_tmdb=get_tmdb() is not None,
        )

    @app.get("/collections/<slug>")
    def collection_detail(slug: str):
        collection = get_collection(slug)
        if collection is None:
            abort(404)
        tmdb = get_tmdb()
        if tmdb is None:
            return render_template(
                "collection.html",
                collection=collection,
                items=[],
                error="Configura una API key de TMDB en Ajustes para abrir colecciones.",
                page=1,
                total_pages=None,
                prev_page=None,
                next_page=None,
            )
        try:
            page = max(int(request.args.get("page", 1)), 1)
        except (TypeError, ValueError):
            page = 1
        try:
            items, total_pages = tmdb.discover(collection.kind, collection.params, page)
            error = None
        except TMDBError as exc:
            items, total_pages, error = [], None, str(exc)
        return render_template(
            "collection.html",
            collection=collection,
            items=items,
            error=error,
            page=page,
            total_pages=total_pages,
            prev_page=page - 1 if page > 1 else None,
            next_page=page + 1 if total_pages and page < total_pages else None,
        )

    @app.get("/api/watchlist")
    def api_watchlist():
        return jsonify(
            {
                "items": watchlist_client.all(),
                "counts": watchlist_client.counts(),
            }
        )

    @app.post("/api/watchlist")
    def api_watchlist_update():
        payload = request.get_json(silent=True) or {}
        action = str(payload.get("action") or "set").strip().lower()
        item_type = str(payload.get("type") or "").strip()
        item_id = str(payload.get("id") or "").strip()
        if action == "remove":
            removed = watchlist_client.remove(item_type, item_id)
            return jsonify({"ok": removed, "counts": watchlist_client.counts()})
        status = str(payload.get("status") or "guardada").strip().lower()
        try:
            item = watchlist_client.set(payload, status)
        except WatchlistError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(
            {
                "ok": True,
                "item": item,
                "counts": watchlist_client.counts(),
            }
        )

    @app.get("/archive")
    def archive_page():
        query = (request.args.get("q") or "").strip()
        kind = request.args.get("type")
        if not kind:
            kind = "all" if query else "movie"
        if kind not in ("all", "movie", "series"):
            kind = "all"
        raw_category = request.args.get("category")
        category = (raw_category or "").strip()
        if raw_category is None and not query and kind == "movie":
            category = "Película"
        sort = request.args.get("sort") or ("rating" if query else "classic")
        if sort not in ("classic", "rating", "year", "updated", "title"):
            sort = "classic"
        try:
            page = max(int(request.args.get("page", 1)), 1)
        except (TypeError, ValueError):
            page = 1

        items: list[dict[str, Any]] = []
        total = 0
        per_page = 60
        categories: list[dict[str, Any]] = []
        count = 0
        error = None
        try:
            items, total, per_page = archive_client.search(
                query, kind=kind, category=category, page=page, sort=sort
            )
            categories = archive_client.categories(kind)
            count = archive_client.count()
        except ArchiveError as exc:
            error = str(exc)

        total_pages = max((total + per_page - 1) // per_page, 1) if total else 1
        return render_template(
            "archive.html",
            query=query,
            kind=kind,
            category=category,
            sort=sort,
            items=items,
            total=total,
            count=count,
            page=page,
            total_pages=total_pages,
            prev_page=page - 1 if page > 1 else None,
            next_page=page + 1 if page < total_pages else None,
            categories=categories,
            error=error,
        )

    @app.get("/title/<kind>/<imdb_id>")
    def title_detail(kind: str, imdb_id: str):
        if kind not in ("movie", "series"):
            abort(404)

        tmdb = get_tmdb()
        tmdb_id: int | None = None
        used_tmdb = False
        cinemeta_meta: dict[str, Any] | None = None

        if imdb_id.startswith("tmdb:"):
            if tmdb is None:
                abort(404)
            try:
                tmdb_id = int(imdb_id.split(":", 1)[1])
            except (IndexError, ValueError):
                abort(404)
            try:
                meta = tmdb.details(kind, tmdb_id)
                used_tmdb = True
            except TMDBError:
                abort(404)
            imdb_id = str(meta.get("imdb_id") or "")
        else:
            try:
                cinemeta_meta = catalog_client.meta(kind, imdb_id)
            except CatalogError as exc:
                return render_template("error.html", message=str(exc)), 502
            if cinemeta_meta is None:
                abort(404)
            meta = cinemeta_meta
            _apply_spanish_meta(meta, imdb_id, spanish_client)

            if tmdb is not None:
                try:
                    found = tmdb.find_by_imdb(imdb_id, kind)
                    if found and found[0] == kind:
                        _, tmdb_id = found
                        tmdb_meta = tmdb.details(kind, tmdb_id)
                        fallback_description = meta.get("description")
                        fallback_source = meta.get("description_source")
                        fallback_url = meta.get("description_url")
                        fallback_name = meta.get("name")
                        meta = tmdb_meta
                        if not meta.get("description") and fallback_description:
                            meta["description"] = fallback_description
                            meta["description_source"] = fallback_source
                            meta["description_url"] = fallback_url
                        if not meta.get("name") and fallback_name:
                            meta["name"] = fallback_name
                        used_tmdb = True
                except TMDBError:
                    used_tmdb = False

        if not imdb_id.startswith("tt"):
            imdb_id = str(meta.get("imdb_id") or "")
        if not meta.get("description") and imdb_id.startswith("tt"):
            _apply_spanish_meta(meta, imdb_id, spanish_client)

        meta["type"] = kind
        meta["id"] = imdb_id or meta.get("id") or f"tmdb:{tmdb_id}"
        meta.setdefault("rating_source", "IMDb")
        meta.setdefault("metadata_source", "Cinemeta")
        source_id = imdb_id if imdb_id.startswith("tt") else ""

        if used_tmdb and kind == "series" and tmdb is not None and tmdb_id is not None:
            season_numbers = [
                int(season["season"])
                for season in meta.get("seasons", [])
                if season.get("season")
            ]
            try:
                seasons = tmdb.all_seasons(tmdb_id, season_numbers)
            except TMDBError:
                seasons = {}
            if not seasons and cinemeta_meta is not None:
                seasons = _group_cinemeta_seasons(cinemeta_meta)
        else:
            seasons = _group_cinemeta_seasons(meta) if kind == "series" else {}

        local_item = None
        if source_id:
            try:
                items = library_mod.scan(library_dirs(), catalog_client)
                local_item = library_mod.find_by_imdb(items, source_id)
            except Exception:
                local_item = None
        local_episodes = _local_episodes(local_item)
        local_movie = (
            local_item.main_file
            if local_item is not None and local_item.kind == "movie"
            else None
        )
        episode_count = sum(len(episodes) for episodes in seasons.values())

        related: list[dict[str, Any]] = []
        related_genre = ""
        if meta.get("genres"):
            genre = str(meta["genres"][0])
            genre_en = RELATED_GENRE_KEYS.get(genre) or next(
                (key for key, value in GENRE_LABELS.items() if value == genre), genre
            )
            related_genre = GENRE_LABELS.get(genre_en, genre)
            try:
                related = [
                    item
                    for item in catalog_client.catalog(
                        kind, "top", extra="genre=" + quote(genre_en, safe="")
                    )
                    if item.get("id") != source_id
                ][:14]
            except CatalogError:
                related = []
        _localize_cards(related, spanish_client)
        watched = watchlist_client.get(kind, str(meta.get("id") or ""))

        return render_template(
            "detail.html",
            meta=meta,
            watch_status=str(watched.get("status") or "") if watched else "",
            watchlist_counts=watchlist_client.counts(),
            seasons=seasons,
            local_item=local_item,
            local_episodes=local_episodes,
            local_movie=local_movie,
            default_season=next(iter(seasons)) if seasons else None,
            episode_count=episode_count,
            has_alldebrid=bool(api_key()),
            related=related,
            related_genre=related_genre,
            source_id=source_id,
        )

    @app.get("/library")
    def library_page():
        refresh = request.args.get("refresh") == "1"
        items: list[library_mod.LibraryItem] = []
        error = None
        try:
            items = library_mod.scan(library_dirs(), catalog_client, refresh=refresh)
        except Exception as exc:  # noqa: BLE001
            error = f"No se pudo leer la biblioteca: {exc}"
        movies = [item for item in items if item.kind == "movie"]
        series = [item for item in items if item.kind == "series"]
        return render_template(
            "library.html",
            movies=movies,
            series=series,
            total=len(items),
            error=error,
            folders=library_dirs(),
            watch_groups={
                status: watchlist_client.by_status(status) for status in STATUSES
            },
            watch_counts=watchlist_client.counts(),
        )

    @app.get("/library/item/<key>")
    def library_item_page(key: str):
        try:
            items = library_mod.scan(library_dirs(), catalog_client)
        except Exception as exc:  # noqa: BLE001
            return render_template("error.html", message=str(exc)), 500
        item = library_mod.find_by_key(items, key)
        if item is None:
            abort(404)

        meta = None
        if item.imdb_id:
            tmdb = get_tmdb()
            if tmdb is not None:
                try:
                    found = tmdb.find_by_imdb(item.imdb_id, item.kind)
                    if found and found[0] == item.kind:
                        meta = tmdb.details(found[0], found[1])
                except TMDBError:
                    meta = None
            if meta is None:
                try:
                    meta = catalog_client.meta(item.kind, item.imdb_id)
                    if meta:
                        _apply_spanish_meta(meta, item.imdb_id, spanish_client)
                except CatalogError:
                    meta = None
            elif not meta.get("description"):
                _apply_spanish_meta(meta, item.imdb_id, spanish_client)
            if meta:
                meta["type"] = item.kind
                meta.setdefault("rating_source", "IMDb")
        local_episodes = _local_episodes(item)
        return render_template(
            "library_item.html",
            item=item,
            meta=meta,
            local_episodes=local_episodes,
            has_alldebrid=bool(api_key()),
        )

    @app.get("/downloads")
    def downloads_page():
        snapshot = manager.snapshot()
        return render_template(
            "downloads.html",
            snapshot=snapshot,
            folder=download_dir(),
            has_alldebrid=bool(api_key()),
        )

    @app.get("/cloud")
    def cloud_page():
        saved: list[dict[str, Any]] = []
        recent: list[dict[str, Any]] = []
        error = None
        key = api_key()
        if key:
            api = AllDebrid(key)
            try:
                saved = [
                    item for item in api.user_links() if isinstance(item, dict)
                ]
            except AllDebridError as exc:
                error = describe_error(exc)
            try:
                recent = [
                    item for item in api.user_history() if isinstance(item, dict)
                ]
            except AllDebridError as exc:
                error = error or describe_error(exc)
        saved.sort(key=lambda item: int(item.get("date") or 0), reverse=True)
        recent.sort(key=lambda item: int(item.get("date") or 0), reverse=True)
        return render_template(
            "cloud.html",
            saved=saved,
            recent=recent,
            error=error,
            has_alldebrid=bool(key),
        )

    @app.post("/api/cloud/save")
    def api_cloud_save():
        payload = request.get_json(silent=True) or {}
        raw = payload.get("links")
        links = raw if isinstance(raw, list) else [payload.get("link")]
        links = [
            str(link).strip()
            for link in links
            if str(link or "").strip().startswith(("http://", "https://"))
        ]
        if not links:
            return jsonify({"error": "Falta un enlace http(s)"}), 400
        try:
            AllDebrid(api_key()).save_links(links)
        except AllDebridError as exc:
            return jsonify({"error": describe_error(exc)}), 400
        return jsonify({"ok": True})

    @app.post("/api/cloud/delete")
    def api_cloud_delete():
        payload = request.get_json(silent=True) or {}
        raw = payload.get("links")
        links = raw if isinstance(raw, list) else [payload.get("link")]
        links = [str(link).strip() for link in links if str(link or "").strip()]
        if not links:
            return jsonify({"error": "Falta el enlace"}), 400
        try:
            api = AllDebrid(api_key())
            if payload.get("history"):
                api.delete_history_links(links)
            else:
                api.delete_saved_links(links)
        except AllDebridError as exc:
            return jsonify({"error": describe_error(exc)}), 400
        return jsonify({"ok": True})

    @app.get("/settings")
    def settings_page():
        return render_template("settings.html", **_settings_context())

    @app.post("/settings")
    def settings_save():
        config = load_config()
        error = None
        try:
            new_download_dir = (request.form.get("download_dir") or "").strip()
            if new_download_dir:
                folder = Path(new_download_dir).expanduser()
                folder.mkdir(parents=True, exist_ok=True)
                config["download_dir"] = str(folder)

            raw_dirs = request.form.get("library_dirs") or ""
            folders = []
            for line in raw_dirs.splitlines():
                line = line.strip()
                if not line:
                    continue
                folder = Path(line).expanduser()
                folder.mkdir(parents=True, exist_ok=True)
                folders.append(str(folder))
            if folders:
                config["library_dirs"] = folders
            else:
                config.pop("library_dirs", None)

            raw_addons = request.form.get("stremio_addons") or ""
            addons = []
            for line in raw_addons.splitlines():
                line = line.strip()
                if not line:
                    continue
                if urlparse(line).scheme not in ("http", "https"):
                    raise ValueError(f"Addon no válido: {line}")
                addons.append(line)
            if addons:
                config["stremio_addons"] = addons
            else:
                config.pop("stremio_addons", None)

            player = (request.form.get("player") or "auto").strip()
            if player not in ("auto", "vlc", "mpv", "system"):
                player = "auto"
            config["player"] = player
            config["vlc_path"] = (request.form.get("vlc_path") or "").strip()

            new_key = (request.form.get("api_key") or "").strip()
            if request.form.get("clear_api_key") == "on":
                config.pop("api_key", None)
            elif new_key:
                config["api_key"] = new_key

            new_tmdb_key = (request.form.get("tmdb_api_key") or "").strip()
            if request.form.get("clear_tmdb_key") == "on":
                config.pop("tmdb_api_key", None)
            elif new_tmdb_key:
                config["tmdb_api_key"] = new_tmdb_key

            save_config(config)
        except (OSError, ValueError) as exc:
            error = str(exc)

        if error:
            return render_template("settings.html", **_settings_context(error)), 400
        return redirect(url_for("settings_page", saved=1))

    # ------------------------------------------------------------------ API

    @app.get("/api/sources")
    def api_sources():
        kind = request.args.get("type") or ""
        imdb_id = request.args.get("id") or ""
        title = (request.args.get("title") or "").strip()
        original_title = (request.args.get("original_title") or "").strip()
        alt_titles = (request.args.get("alt_titles") or "").strip()
        year = (request.args.get("year") or "").strip()
        tmdb_id = _int_or_none(request.args.get("tmdb"))
        season = _int_or_none(request.args.get("season"))
        episode = _int_or_none(request.args.get("episode"))
        anime = request.args.get("anime") == "1"
        exhaustive = request.args.get("exhaustive") == "1"
        addons = tuple(stremio_addons())
        if exhaustive:
            addons = tuple(dict.fromkeys([*addons, *EXHAUSTIVE_ADDONS]))
        cache_key = (
            kind,
            imdb_id,
            title,
            original_title,
            alt_titles,
            year,
            tmdb_id,
            season,
            episode,
            anime,
            addons,
            exhaustive,
            request.host_url,
        )
        now = time.time()
        with _sources_lock:
            cached = _sources_cache.get(cache_key)
            if cached and cached[0] > now:
                sources, errors, discarded, partial = cached[1]
                return jsonify(
                    {"sources": sources, "errors": errors, "discarded": discarded, "partial": partial}
                )

        resolver_url = request.host_url.rstrip("/") + "/api/online/vidara/{filecode}"
        addon_key = api_key()

        def load_seriesgod() -> tuple[list[dict[str, Any]], str | None]:
            if kind != "series" or not season or not episode or not title:
                return [], None
            try:
                return (
                    seriesgod_client.episode_sources(
                        title, year, season, episode, resolver_url
                    ),
                    None,
                )
            except SeriesGodError as exc:
                return [], str(exc)

        def load_playlatin() -> tuple[list[dict[str, Any]], str | None]:
            if not imdb_id.startswith("tt") or not title:
                return [], None
            try:
                if kind == "movie":
                    return playlatin_movie_sources(imdb_id, title, year), None
                if kind == "series" and season and episode:
                    return (
                        playlatin_series_sources(
                            imdb_id, title, year, season, episode
                        ),
                        None,
                    )
            except PlayLatinError as exc:
                return [], str(exc)
            return [], None

        def load_tubepelis() -> tuple[list[dict[str, Any]], str | None]:
            if kind != "movie" or not title:
                return [], None
            try:
                return tubepelis_movie_sources(title, year), None
            except TubePelisError as exc:
                return [], str(exc)

        def load_pelisforte() -> tuple[list[dict[str, Any]], str | None]:
            if kind != "movie" or not title:
                return [], None
            try:
                return pelisforte_movie_sources(title, year), None
            except PelisForteError as exc:
                return [], str(exc)

        def load_verpeliculasonline() -> tuple[list[dict[str, Any]], str | None]:
            if kind != "movie" or not title:
                return [], None
            try:
                return (
                    verpeliculasonline_sources(
                        title,
                        original_title=original_title,
                        alt_titles=[
                            part.strip()
                            for part in alt_titles.split("|")
                            if part.strip()
                        ],
                        year=year,
                        kind=kind,
                    ),
                    None,
                )
            except VerPeliculasError as exc:
                return [], str(exc)

        def load_pelisppedia() -> tuple[list[dict[str, Any]], str | None]:
            if not title or kind not in ("movie", "series"):
                return [], None
            if kind == "series" and (not season or not episode):
                return [], None
            try:
                return (
                    pelisppedia_sources(
                        title,
                        original_title=original_title,
                        alt_titles=[
                            part.strip()
                            for part in alt_titles.split("|")
                            if part.strip()
                        ],
                        year=year,
                        kind=kind,
                        season=season,
                        episode=episode,
                        anime=anime,
                    ),
                    None,
                )
            except PelisPediaError as exc:
                return [], str(exc)

        def load_pelisgo() -> tuple[list[dict[str, Any]], str | None]:
            if kind not in ("movie", "series") or not title:
                return [], None
            if kind == "series" and (not season or not episode):
                return [], None
            try:
                return (
                    pelisgo_sources(
                        title,
                        original_title=original_title,
                        alt_titles=[
                            part.strip()
                            for part in alt_titles.split("|")
                            if part.strip()
                        ],
                        year=year,
                        kind=kind,
                        season=season,
                        episode=episode,
                    ),
                    None,
                )
            except PelisGoError as exc:
                return [], str(exc)

        def load_cinelibre() -> tuple[list[dict[str, Any]], str | None]:
            if kind != "movie" or not title:
                return [], None
            try:
                return (
                    cinelibre_sources(
                        title,
                        original_title=original_title,
                        alt_titles=[
                            part.strip()
                            for part in alt_titles.split("|")
                            if part.strip()
                        ],
                        year=year,
                        kind=kind,
                    ),
                    None,
                )
            except CineLibreError as exc:
                return [], str(exc)

        def load_descargasdd() -> tuple[list[dict[str, Any]], str | None]:
            if not title or kind not in ("movie", "series"):
                return [], None
            if kind == "series" and (not season or not episode):
                return [], None
            try:
                return (
                    descargasdd_sources(
                        title,
                        original_title=original_title,
                        alt_titles=[
                            part.strip()
                            for part in alt_titles.split("|")
                            if part.strip()
                        ],
                        year=year,
                        kind=kind,
                        season=season,
                        episode=episode,
                    ),
                    None,
                )
            except DescargasDDError as exc:
                return [], str(exc)

        def load_veranimes() -> tuple[list[dict[str, Any]], str | None]:
            if not anime or not title:
                return [], None
            try:
                return (
                    veranimes_sources(
                        title,
                        original_title=original_title,
                        alt_titles=[
                            part.strip()
                            for part in alt_titles.split("|")
                            if part.strip()
                        ],
                        year=year,
                        kind=kind,
                        season=season,
                        episode=episode,
                        anime=anime,
                    ),
                    None,
                )
            except VerAnimesError as exc:
                return [], str(exc)

        def load_jkanime() -> tuple[list[dict[str, Any]], str | None]:
            if not anime or not title:
                return [], None
            if kind == "series" and (not season or not episode):
                return [], None
            try:
                return (
                    jkanime_sources(
                        title,
                        original_title=original_title,
                        alt_titles=[
                            part.strip()
                            for part in alt_titles.split("|")
                            if part.strip()
                        ],
                        year=year,
                        kind=kind,
                        season=season,
                        episode=episode,
                    ),
                    None,
                )
            except JKAnimeError as exc:
                return [], str(exc)

        def load_animeav1() -> tuple[list[dict[str, Any]], str | None]:
            if not anime or not title:
                return [], None
            try:
                return (
                    animeav1_sources(
                        title,
                        original_title=original_title,
                        alt_titles=[
                            part.strip()
                            for part in alt_titles.split("|")
                            if part.strip()
                        ],
                        year=year,
                        kind=kind,
                        season=season,
                        episode=episode,
                    ),
                    None,
                )
            except AnimeAV1Error as exc:
                return [], str(exc)

        def load_animed23() -> tuple[list[dict[str, Any]], str | None]:
            if not anime or not title:
                return [], None
            try:
                return (
                    animed23_sources(
                        title,
                        original_title=original_title,
                        alt_titles=[
                            part.strip()
                            for part in alt_titles.split("|")
                            if part.strip()
                        ],
                        year=year,
                        kind=kind,
                        season=season,
                        episode=episode,
                    ),
                    None,
                )
            except AnimeD23Error as exc:
                return [], str(exc)

        def load_poseidon() -> tuple[list[dict[str, Any]], str | None]:
            if kind != "movie" or not title:
                return [], None
            try:
                host_sources = poseidon_client.movie_sources(title, year, tmdb_id)
            except PoseidonError as exc:
                return [], str(exc)
            try:
                online_sources = poseidon_client.online_sources(
                    title, year, tmdb_id
                )
            except PoseidonError:
                online_sources = []
            if not host_sources or not addon_key:
                return online_sources + host_sources, None
            verified: list[dict[str, Any]] = []
            try:
                ad_api = AllDebrid(addon_key)
                for host_source in host_sources:
                    try:
                        infos = ad_api.link_infos([str(host_source.get("url") or "")])
                    except AllDebridError:
                        continue
                    if not infos or not isinstance(infos[0], dict):
                        continue
                    info = infos[0]
                    if info.get("error"):
                        continue
                    host_source["size"] = _int_or_none(info.get("size")) or 0
                    if info.get("filename"):
                        host_source["filename"] = (
                            f"{host_source['filename'].rsplit('.', 1)[0]}"
                            f".{str(info['filename']).rsplit('.', 1)[-1]}"
                        )
                    verified.append(host_source)
            except AllDebridError:
                return online_sources + host_sources, None
            return online_sources + verified, None

        pool = ThreadPoolExecutor(max_workers=16)
        tasks = {
            "sources": pool.submit(
                fetch_sources,
                kind,
                imdb_id,
                season=season,
                episode=episode,
                addons=addons,
                deadline=25.0 if exhaustive else 7.5,
                timeout=(6, 22) if exhaustive else (4, 7),
            ),
            "seriesgod": pool.submit(load_seriesgod),
            "poseidon": pool.submit(load_poseidon),
            "playlatin": pool.submit(load_playlatin),
            "tubepelis": pool.submit(load_tubepelis),
            "pelisforte": pool.submit(load_pelisforte),
            "pelisppedia": pool.submit(load_pelisppedia),
            "pelisgo": pool.submit(load_pelisgo),
            "descargasdd": pool.submit(load_descargasdd),
            "cinelibre": pool.submit(load_cinelibre),
            "verpeliculasonline": pool.submit(load_verpeliculasonline),
            "veranimes": pool.submit(load_veranimes),
            "jkanime": pool.submit(load_jkanime),
            "animeav1": pool.submit(load_animeav1),
            "animed23": pool.submit(load_animed23),
        }
        done, pending = wait(tasks.values(), timeout=30.0 if exhaustive else 15.0)
        pool.shutdown(wait=False, cancel_futures=True)
        partial = bool(pending)

        sources: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        discarded = 0
        try:
            sources, errors, discarded = tasks["sources"].result(timeout=0.01)
            if any("tiempo de espera" in item.get("error", "") for item in errors):
                partial = True
        except SourcesError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception:
            partial = True
            errors.append(
                {"addon": "Fuentes", "error": "no se pudieron cargar a tiempo"}
            )

        if tasks["seriesgod"].done():
            try:
                online_sources, series_error = tasks["seriesgod"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "Seriesgod", "error": str(exc)})
            else:
                if series_error:
                    errors.append({"addon": "Seriesgod", "error": series_error})
                else:
                    for online_source in reversed(online_sources):
                        sources.insert(0, online_source)
        else:
            partial = True
            errors.append({"addon": "Seriesgod", "error": "tiempo de espera agotado"})

        if tasks["poseidon"].done():
            try:
                host_sources, poseidon_error = tasks["poseidon"].result(timeout=0.01)
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "PoseidonHD2", "error": str(exc)})
            else:
                if poseidon_error:
                    errors.append({"addon": "PoseidonHD2", "error": poseidon_error})
                else:
                    for host_source in reversed(host_sources):
                        sources.insert(0, host_source)
        else:
            errors.append({"addon": "PoseidonHD2", "error": "tiempo de espera agotado"})
            if kind == "movie" and title:
                partial = True

        if tasks["playlatin"].done():
            try:
                playlatin_sources, playlatin_error = tasks["playlatin"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "PlayLatinSRC", "error": str(exc)})
            else:
                if playlatin_error:
                    errors.append(
                        {"addon": "PlayLatinSRC", "error": playlatin_error}
                    )
                    if kind in ("movie", "series") and title:
                        partial = True
                else:
                    for playlatin_source in reversed(playlatin_sources):
                        sources.insert(0, playlatin_source)
        else:
            errors.append(
                {"addon": "PlayLatinSRC", "error": "tiempo de espera agotado"}
            )
            if kind in ("movie", "series") and title:
                partial = True

        if tasks["descargasdd"].done():
            try:
                descargas_result, descargas_error = tasks["descargasdd"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "DescargasDD", "error": str(exc)})
            else:
                if descargas_error:
                    errors.append(
                        {"addon": "DescargasDD", "error": descargas_error}
                    )
                    if kind in ("movie", "series") and title:
                        partial = True
                else:
                    for descargas_source in reversed(descargas_result):
                        sources.insert(0, descargas_source)
        else:
            errors.append(
                {"addon": "DescargasDD", "error": "tiempo de espera agotado"}
            )
            if kind in ("movie", "series") and title:
                partial = True

        if tasks["tubepelis"].done():
            try:
                tubepelis_sources, tubepelis_error = tasks["tubepelis"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "TubePelis", "error": str(exc)})
            else:
                if tubepelis_error:
                    errors.append({"addon": "TubePelis", "error": tubepelis_error})
                else:
                    for tubepelis_source in reversed(tubepelis_sources):
                        sources.insert(0, tubepelis_source)
        else:
            errors.append({"addon": "TubePelis", "error": "tiempo de espera agotado"})
            if kind == "movie":
                partial = True

        if tasks["pelisforte"].done():
            try:
                pelisforte_sources, pelisforte_error = tasks["pelisforte"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "PelisForte", "error": str(exc)})
            else:
                if pelisforte_error:
                    errors.append({"addon": "PelisForte", "error": pelisforte_error})
                else:
                    for pelisforte_source in reversed(pelisforte_sources):
                        sources.insert(0, pelisforte_source)
        else:
            errors.append({"addon": "PelisForte", "error": "tiempo de espera agotado"})
            if kind == "movie":
                partial = True

        if tasks["pelisppedia"].done():
            try:
                pelisppedia_result, pelisppedia_error = tasks[
                    "pelisppedia"
                ].result(timeout=0.01)
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "PelisPedia", "error": str(exc)})
            else:
                if pelisppedia_error:
                    errors.append(
                        {"addon": "PelisPedia", "error": pelisppedia_error}
                    )
                    if kind in ("movie", "series") and title:
                        partial = True
                else:
                    for pelisppedia_source in reversed(pelisppedia_result):
                        sources.insert(0, pelisppedia_source)
        else:
            errors.append(
                {"addon": "PelisPedia", "error": "tiempo de espera agotado"}
            )
            if kind in ("movie", "series") and title:
                partial = True

        if tasks["pelisgo"].done():
            try:
                pelisgo_result, pelisgo_error = tasks["pelisgo"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "PelisGO", "error": str(exc)})
            else:
                if pelisgo_error:
                    errors.append({"addon": "PelisGO", "error": pelisgo_error})
                    if kind in ("movie", "series") and title:
                        partial = True
                else:
                    for pelisgo_source in reversed(pelisgo_result):
                        sources.insert(0, pelisgo_source)
        else:
            errors.append(
                {"addon": "PelisGO", "error": "tiempo de espera agotado"}
            )
            if kind in ("movie", "series") and title:
                partial = True

        if tasks["cinelibre"].done():
            try:
                cinelibre_result, cinelibre_error = tasks["cinelibre"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "CineLibre", "error": str(exc)})
            else:
                if cinelibre_error:
                    errors.append({"addon": "CineLibre", "error": cinelibre_error})
                    if kind == "movie" and title:
                        partial = True
                else:
                    for cinelibre_source in reversed(cinelibre_result):
                        sources.insert(0, cinelibre_source)
        else:
            errors.append(
                {"addon": "CineLibre", "error": "tiempo de espera agotado"}
            )
            if kind == "movie" and title:
                partial = True

        if tasks["verpeliculasonline"].done():
            try:
                vpo_sources, vpo_error = tasks["verpeliculasonline"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "VerPeliculasOnline", "error": str(exc)})
            else:
                if vpo_error:
                    errors.append(
                        {"addon": "VerPeliculasOnline", "error": vpo_error}
                    )
                    if kind == "movie" and title:
                        partial = True
                else:
                    for vpo_source in reversed(vpo_sources):
                        sources.insert(0, vpo_source)
        else:
            errors.append(
                {"addon": "VerPeliculasOnline", "error": "tiempo de espera agotado"}
            )
            if kind == "movie" and title:
                partial = True

        if tasks["veranimes"].done():
            try:
                veranimes_result, veranimes_error = tasks["veranimes"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "VerAnimes", "error": str(exc)})
            else:
                if veranimes_error:
                    errors.append(
                        {"addon": "VerAnimes", "error": veranimes_error}
                    )
                else:
                    for veranimes_source in reversed(veranimes_result):
                        sources.insert(0, veranimes_source)
        else:
            errors.append(
                {"addon": "VerAnimes", "error": "tiempo de espera agotado"}
            )
            if anime:
                partial = True

        if tasks["jkanime"].done():
            try:
                jkanime_result, jkanime_error = tasks["jkanime"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "JKAnime", "error": str(exc)})
            else:
                if jkanime_error:
                    errors.append({"addon": "JKAnime", "error": jkanime_error})
                    if anime:
                        partial = True
                else:
                    for jkanime_source in reversed(jkanime_result):
                        sources.insert(0, jkanime_source)
        else:
            errors.append(
                {"addon": "JKAnime", "error": "tiempo de espera agotado"}
            )
            if anime:
                partial = True

        if tasks["animeav1"].done():
            try:
                anime_sources, anime_error = tasks["animeav1"].result(timeout=0.01)
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "AnimeAV1", "error": str(exc)})
            else:
                if anime_error:
                    errors.append({"addon": "AnimeAV1", "error": anime_error})
                else:
                    for anime_source in reversed(anime_sources):
                        sources.insert(0, anime_source)
        else:
            errors.append({"addon": "AnimeAV1", "error": "tiempo de espera agotado"})
            if anime:
                partial = True

        if tasks["animed23"].done():
            try:
                animed23_result, animed23_error = tasks["animed23"].result(
                    timeout=0.01
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"addon": "AnimeD23", "error": str(exc)})
            else:
                if animed23_error:
                    errors.append({"addon": "AnimeD23", "error": animed23_error})
                else:
                    for animed23_source in reversed(animed23_result):
                        sources.insert(0, animed23_source)
        else:
            errors.append({"addon": "AnimeD23", "error": "tiempo de espera agotado"})
            if anime:
                partial = True

        # Los addons de streaming devuelven URLs externas que VLC no siempre
        # puede abrir. Se registran en el proxy local y se sirven desde aquí.
        host_prefix = request.host_url.rstrip("/")
        for source in sources:
            url = str(source.get("url") or "")
            if url.startswith("/"):
                source["url"] = host_prefix + url
                continue
            if not source.get("direct") or not url or url.startswith(host_prefix):
                continue
            try:
                token = register(url, source.get("headers"))
            except StreamProxyError:
                source["direct"] = False
                source["kind"] = "link"
                source["downloadable"] = True
                continue
            source["url"] = f"{host_prefix}/api/stream/proxy/{token}"
            source.pop("headers", None)

        if not partial:
            cache_ttl = 120 if any(source.get("direct") for source in sources) else 300
            with _sources_lock:
                _sources_cache[cache_key] = (
                    now + cache_ttl,
                    (sources, errors, discarded, partial),
                )
        return jsonify(
            {"sources": sources, "errors": errors, "discarded": discarded, "partial": partial}
        )

    @app.get("/api/stream/proxy/<token>")
    def api_stream_proxy(token: str):
        try:
            return proxy_response(token)
        except StreamProxyError as exc:
            return jsonify({"error": str(exc)}), 502

    @app.get("/api/cinelibre/hls/<video_id>")
    def api_cinelibre_hls(video_id: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id or ""):
            abort(404)
        language = request.args.get("lang") or "es"
        if language not in ("es", "en"):
            language = "es"
        try:
            info = cinelibre_stream_info(video_id, language)
        except CineLibreError as exc:
            return jsonify({"error": str(exc)}), 502
        audio_uri = proxy_local_url(info["audio_url"], info["audio_headers"])
        video_uri = proxy_local_url(info["video_url"], info["video_headers"])
        body = cinelibre_master_playlist(
            video_uri,
            audio_uri,
            width=int(info.get("width") or 0),
            height=int(info.get("height") or 0),
            bandwidth=int(info.get("bandwidth") or 0),
            language=str(info.get("language") or language),
        )
        response = Response(body, status=200, content_type=PLAYLIST_TYPE)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/online/vidara/<filecode>")
    def api_online_vidara(filecode: str):
        try:
            payload = seriesgod_client.resolve_vidara_filecode(filecode)
        except SeriesGodError as exc:
            return jsonify({"error": str(exc)}), 502
        token = encode_url(str(payload["streaming_url"]))
        return redirect(url_for("api_online_hls", token=token), code=302)

    @app.get("/api/online/hls/<token>")
    def api_online_hls(token: str):
        try:
            return hls_proxy_response(token)
        except HlsProxyError as exc:
            return jsonify({"error": str(exc)}), 502

    @app.post("/api/downloads")
    def api_add_download():
        payload = request.get_json(silent=True) or request.form.to_dict()
        try:
            job_id = manager.add_download(payload)
        except AllDebridError as exc:
            return jsonify({"error": describe_error(exc)}), 400
        except (ValueError, DownloadError) as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"ok": True, "id": job_id})

    @app.get("/api/downloads")
    def api_downloads():
        return jsonify(manager.snapshot())

    @app.post("/api/downloads/<int:job_id>/cancel")
    def api_cancel(job_id: int):
        return jsonify({"ok": manager.cancel(job_id)})

    @app.post("/api/downloads/<int:job_id>/retry")
    def api_retry(job_id: int):
        return jsonify({"ok": manager.retry(job_id)})

    @app.delete("/api/downloads/<int:job_id>")
    def api_remove(job_id: int):
        return jsonify({"ok": manager.remove(job_id)})

    @app.post("/api/stream")
    def api_stream():
        payload = request.get_json(silent=True) or {}
        try:
            stream_id = manager.add_stream(payload)
        except AllDebridError as exc:
            return jsonify({"error": describe_error(exc)}), 400
        except (ValueError, DownloadError) as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"ok": True, "id": stream_id})

    @app.get("/api/streams/<stream_id>")
    def api_stream_status(stream_id: str):
        state = manager.get_stream(stream_id)
        if state is None:
            return jsonify({"error": "Stream no encontrado"}), 404
        return jsonify(state)

    @app.post("/api/streams/<stream_id>/cancel")
    def api_stream_cancel(stream_id: str):
        return jsonify({"ok": manager.cancel_stream(stream_id)})

    @app.get("/api/local/media")
    def api_local_media():
        try:
            path = _allowed_path(str(request.args.get("path") or ""))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        try:
            return send_file(path, conditional=True)
        except OSError as exc:
            return jsonify({"error": f"No se pudo abrir el archivo: {exc}"}), 404

    @app.post("/api/transcode")
    def api_transcode():
        payload = request.get_json(silent=True) or {}
        local_path = str(payload.get("path") or "").strip()
        if local_path:
            try:
                local_path = str(_allowed_path(local_path))
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
        try:
            data = transcode_start(
                url=str(payload.get("url") or "").strip(),
                path=local_path,
                title=str(payload.get("title") or payload.get("filename") or ""),
            )
        except TranscodeError as exc:
            return jsonify({"error": str(exc)}), 400
        data["playlist"] = url_for(
            "api_transcode_file",
            session_id=data["id"],
            filename="index.m3u8",
        )
        return jsonify(data)

    @app.get("/api/transcode/<session_id>/<path:filename>")
    def api_transcode_file(session_id: str, filename: str):
        try:
            path, content_type = transcode_file_path(session_id, filename)
        except TranscodeError as exc:
            return jsonify({"error": str(exc)}), 404
        response = send_file(path, mimetype=content_type, conditional=True)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/transcode/<session_id>/stop")
    def api_transcode_stop(session_id: str):
        return jsonify({"ok": transcode_stop(session_id)})

    @app.post("/api/play")
    def api_play():
        payload = request.get_json(silent=True) or {}
        try:
            path = _allowed_path(str(payload.get("path") or ""))
            player_name = play(str(path), player_settings())
        except (ValueError, PlayerError) as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"ok": True, "message": f"Reproduciendo en {player_name}"})

    @app.after_request
    def _api_no_store(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", message="No encontrado"), 404

    return app
