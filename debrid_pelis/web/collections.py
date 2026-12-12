"""Colecciones editoriales de VELORA.

Cada colección es una consulta curada de TMDB. No son listas estáticas: se
refrescan con el catálogo y mantienen la identidad editorial de la portada.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Collection:
    slug: str
    title: str
    kicker: str
    description: str
    kind: str
    params: dict[str, Any] = field(default_factory=dict)
    tone: str = "gold"
    glyph: str = "aperture"


COLLECTIONS: tuple[Collection, ...] = (
    Collection(
        slug="joyas-ocultas",
        title="Joyas ocultas",
        kicker="Selección editorial",
        description=(
            "Películas que no salieron en todos los carteles pero que merecen "
            "una sesión con luz baja y móvil en silencio."
        ),
        kind="movie",
        params={
            "sort_by": "vote_average.desc",
            "vote_count.gte": 300,
            "vote_count.lte": 1800,
            "vote_average.gte": 7.3,
            "vote_average.lte": 8.6,
            "with_runtime.lte": 150,
        },
        tone="gold",
        glyph="spark",
    ),
    Collection(
        slug="grandes-directores",
        title="Grandes directores",
        kicker="Colección temática",
        description=(
            "Kubrick, Scorsese, Spielberg, Almodóvar, Nolan, Fincher, Villeneuve "
            "y Miyazaki en una misma sala."
        ),
        kind="movie",
        params={
            "with_crew": "240|1032|488|3093|525|7467|137427|608",
            "sort_by": "vote_average.desc",
            "vote_count.gte": 400,
        },
        tone="ivory",
        glyph="director",
    ),
    Collection(
        slug="decada-1950",
        title="Los años 50",
        kicker="Colección · Década",
        description="Elegancia, sombras y primeros grandes formatos.",
        kind="movie",
        params={
            "primary_release_date.gte": "1950-01-01",
            "primary_release_date.lte": "1959-12-31",
            "sort_by": "vote_average.desc",
            "vote_count.gte": 80,
        },
        tone="silver",
        glyph="decade",
    ),
    Collection(
        slug="decada-1970",
        title="Los años 70",
        kicker="Colección · Década",
        description="El Nuevo Hollywood, el cine de autor y las salas de barrio.",
        kind="movie",
        params={
            "primary_release_date.gte": "1970-01-01",
            "primary_release_date.lte": "1979-12-31",
            "sort_by": "vote_average.desc",
            "vote_count.gte": 120,
        },
        tone="amber",
        glyph="decade",
    ),
    Collection(
        slug="decada-1990",
        title="Los años 90",
        kicker="Colección · Década",
        description="VHS, videoclubs y una década que cambió el blockbuster.",
        kind="movie",
        params={
            "primary_release_date.gte": "1990-01-01",
            "primary_release_date.lte": "1999-12-31",
            "sort_by": "vote_average.desc",
            "vote_count.gte": 300,
        },
        tone="blue",
        glyph="decade",
    ),
    Collection(
        slug="ciencia-ficcion",
        title="Ciencia ficción",
        kicker="Colección · Género",
        description="Futuros imposibles, naves, algoritmos y preguntas incómodas.",
        kind="movie",
        params={
            "with_genres": 878,
            "sort_by": "popularity.desc",
            "vote_count.gte": 200,
        },
        tone="cyan",
        glyph="orbit",
    ),
    Collection(
        slug="cine-negro",
        title="Cine negro",
        kicker="Colección · Género",
        description="Gabardinas, neones rotos y decisiones que nunca salen bien.",
        kind="movie",
        params={
            "with_genres": 80,
            "sort_by": "vote_average.desc",
            "vote_count.gte": 80,
        },
        tone="smoke",
        glyph="noir",
    ),
    Collection(
        slug="thriller-psicologico",
        title="Thriller psicológico",
        kicker="Selección editorial",
        description="Películas que se quedan contigo cuando se encienden las luces.",
        kind="movie",
        params={
            "with_genres": 53,
            "sort_by": "vote_average.desc",
            "vote_count.gte": 400,
            "vote_average.gte": 7.0,
        },
        tone="red",
        glyph="eye",
    ),
    Collection(
        slug="cine-espanol",
        title="Cine español",
        kicker="Colección · Origen",
        description="Voces de aquí, en castellano y sin doblaje.",
        kind="movie",
        params={
            "with_original_language": "es",
            "sort_by": "popularity.desc",
            "vote_count.gte": 50,
        },
        tone="gold",
        glyph="sun",
    ),
    Collection(
        slug="series-coreanas",
        title="Series coreanas",
        kicker="Colección · Series",
        description="Tramas imposibles, romanticismo y thrillers de otro ritmo.",
        kind="series",
        params={
            "with_original_language": "ko",
            "sort_by": "popularity.desc",
            "vote_count.gte": 50,
        },
        tone="violet",
        glyph="moon",
    ),
    Collection(
        slug="series-prestigio",
        title="Series de prestigio",
        kicker="Selección editorial",
        description="HBO, Apple, Netflix y compañía cuando apuntan alto.",
        kind="series",
        params={
            "sort_by": "vote_average.desc",
            "vote_count.gte": 500,
            "vote_average.gte": 7.8,
        },
        tone="ivory",
        glyph="screen",
    ),
    Collection(
        slug="animacion-autoral",
        title="Animación autoral",
        kicker="Colección · Género",
        description="Dibujos que no son solo para niños y que se quedan en la retina.",
        kind="movie",
        params={
            "with_genres": 16,
            "without_genres": 10751,
            "sort_by": "vote_average.desc",
            "vote_count.gte": 150,
        },
        tone="teal",
        glyph="ink",
    ),
)

BY_SLUG = {collection.slug: collection for collection in COLLECTIONS}


def get_collection(slug: str) -> Collection | None:
    return BY_SLUG.get(slug)
