"""应用配置：从根目录 .env 读取环境变量并暴露 settings 单例"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "rag-knowledge-base"
    log_level: str = "INFO"
    database_url: str = "postgresql+asyncpg://rag:rag@localhost:5432/rag_kb"

    # ===== COS =====
    cos_secret_id: str = ""
    cos_secret_key: str = ""
    cos_region: str = "ap-chengdu"
    cos_bucket: str = ""
    cors_origins: str = "http://localhost:5173"

    # ===== Embedding（DashScope OpenAI 兼容协议）=====
    embedding_api_key: str = ""
    embedding_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    embedding_model: str = "text-embedding-v3"
    # 维度需与 alembic 迁移中 Vector(N) 保持一致；改维度需要重建表
    embedding_dim: int = 1024
    embedding_batch_size: int = 10

    # ===== chat 相关配置 =====
    chat_api_key: str = ""
    chat_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"  # 默认与 embedding 同 base_url
    chat_model: str = "qwen-plus"
    chat_history_window: int = 5
    retrieval_top_k: int = 5
    retrieval_min_score: float = 0.6

    # ===== 文档上传与切分 =====
    upload_max_size_mb: int = 50
    chunk_size: int = 600
    chunk_overlap: int = 60

    # ===== Query 优化 =====
    # 关掉后 route_query 节点强制走 original，方便对比有/无路由的效果
    query_route_enabled: bool = True
    # Multi-Query 策略生成的子查询数量，过大会增加 embedding 成本
    multi_query_count: int = 3

    # ===== 混合检索 =====
    # 每路（向量 / 关键词）召回数量；设计文档建议候选 20-50
    # 取 20 兼顾召回率与 RRF 融合开销
    retrieval_recall_top_k: int = 20
    # RRF 平滑常数，业界一般用 60；越大排名差异越平缓；k 越小越突出第一名
    rrf_k: int = 60

    # ===== Agentic RAG =====
    # 关掉后图退化为单轮检索，作为单轮 vs agent 循环的对比开关
    agent_loop_enabled: bool = True
    # 最大检索轮次（含首轮）。LLM 决策最多触发 max_rounds-1 次再检索，避免循环调用
    agent_max_rounds: int = 3

    # cos_configured 属性是用来做配置检测的，COS 三个关键字段有一个为空就返回 False，可以用它判断健康检查时是否要跳过 COS 检测。
    @property
    def cos_configured(self) -> bool:
        return bool(self.cos_secret_id and self.cos_secret_key and self.cos_bucket)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

# ========= 代码解释&笔记 =========
# 1.================== Path(__file__) 获取的是当前文件的绝对路径
# print(Path(__file__))             # 输出：D:\Technology\AI\rag-knowledge-base\backend\app\core\config.py


# 2.================== resolve()方法：把路径转成绝对路径，并且消除 `../`、软链接，得到真实完整路径
# print(Path(__file__).resolve())   # 输出：D:\Technology\AI\rag-knowledge-base\backend\app\core\config.py
# 和上面结果是一样的，是因为Path(__file__)拿到的本来就是一个绝对路径

# 通过下面示例就很容易看出区别了
# print(Path("../../")) # 输出：..\..
# print(Path("../../").resolve())   # 输出：D:\Technology\AI\rag-knowledge-base\backend

# 3.================== parents[3]：取向上第 3 级父目录，赋值给 `PROJECT_ROOT`。
# print(Path(__file__).resolve().parents[3]) # 输出：D:\Technology\AI\rag-knowledge-base
