from app.core.config import settings
from app.core.exceptions import ConfigurationError
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

_embeddings: Embeddings | None = None


def get_embeddings() -> Embeddings:
    """向量化"""

    global _embeddings
    if _embeddings is not None:
        return _embeddings

    if not settings.embedding_api_key:
        raise ConfigurationError(
            "Embedding API key 未配置，请在 .env 设置 EMBEDDING_API_KEY"
        )

    _embeddings = OpenAIEmbeddings(
        model=settings.embedding_model,
        api_key=SecretStr(settings.embedding_api_key),
        base_url=settings.embedding_base_url,
        dimensions=settings.embedding_dim,
        chunk_size=settings.embedding_batch_size,
        check_embedding_ctx_length=False,  # 接非 OpenAI 官方端点时的必填项：默认 `True` 会让 LangChain 用 `tiktoken` 按 OpenAI 模型名算 token 并预截断，`text-embedding-v3` 不在它的词表里，容易在请求发出前就报与 DashScope 无关的错。
    )

    return _embeddings
