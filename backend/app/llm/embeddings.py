"""Text embeddings — the single place text becomes a vector.

Both the offline course seeder and the online RAG retriever embed through here, so
courses and gap queries land in the same vector space and cosine distance is
meaningful. The model and dimensions are fixed: they must match the
course_skill_embeddings column (vector 1536), and changing either means re-embedding the
whole corpus.
"""

from collections.abc import Iterable
from functools import lru_cache

from openai import AsyncOpenAI

from app.config import get_settings
from app.nlp.taxonomy import get_skill_by_id

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536


def skill_list_text(skill_ids: Iterable[str]) -> str:
    """Use the same ordered, canonical skill names for courses and live gap queries."""
    names = []
    for skill_id in sorted(set(skill_ids)):
        skill = get_skill_by_id(skill_id)
        names.append(skill.canonical_name if skill else skill_id)
    return ", ".join(names)


@lru_cache(maxsize=1)
def _client() -> AsyncOpenAI:
    """The embeddings client, built once. Lazy so importing this needs no API key."""
    return AsyncOpenAI(api_key=get_settings().openai_api_key)


async def embed_text(text: str) -> list[float]:
    """Embed a single string into one 1536-dim vector."""
    vectors = await embed_texts([text])
    return vectors[0]


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed a batch of strings, returning vectors in the same order as the input."""
    response = await _client().embeddings.create(model=EMBEDDING_MODEL, input=texts)
    return [item.embedding for item in response.data]
