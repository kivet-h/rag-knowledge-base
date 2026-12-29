"""add hybrid retrieval support

Revision ID: 9e2ae8573434
Revises: b0e91a065347
Create Date: 2026-12-24 15:51:48.926438

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "9e2ae8573434"
down_revision: Union[str, Sequence[str], None] = "b0e91a065347"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # op.execute: 直接把 SQL 字符串丢给数据库执行。

    # SQL含义：在数据库中安装并启用 zhparser 扩展。它是 PostgreSQL 的中文分词插件，能把中文按词典切词，供全文检索使用。
    # 这条 SQL 成功的前提：数据库镜像里已经有 zhparser 二进制
    # zhparser 扩展由自定义 postgres.Dockerfile 安装，这里建扩展 + 文本搜索配置
    op.execute("CREATE EXTENSION IF NOT EXISTS zhparser")

    # SQL 含义：创建一个名为 chinese_zh 的文本搜索配置，指定 PARSER = zhparser（用 zhparser 做分词器）。文本搜索配置决定“怎么把文本切成 token 并映射成词元”。
    # 自定义文本搜索配置 chinese_zh：使用 zhparser 切词，仅保留检索意义大的词性，
    op.execute("CREATE TEXT SEARCH CONFIGURATION chinese_zh (PARSER = zhparser)")
    # 过滤掉助词 / 标点 / 量词等噪音 token，避免索引体积膨胀。
    # zhparser 切完词会给每个 token 标上词性（名词 / 动词 / 助词 / 标点 / 量词……），
    # ADD MAPPING FOR n,v,a,i,e,l WITH simple 的作用是告诉 PostgreSQL 只把名词 / 动词 / 形容词 / 习用语 / 叹词 / 习惯用语这 6 类 token 拿来建索引，像【的、了、是】这种直接丢掉。这样索引体积明显更小，召回质量更高。
    # n=名词 v=动词 a=形容词 i=习用语 e=叹词 l=习惯用语
    # simple 是字典名，表示把词元原样转成小写形式、不做词干还原
    op.execute(
        "ALTER TEXT SEARCH CONFIGURATION chinese_zh "
        "ADD MAPPING FOR n,v,a,i,e,l WITH simple"
    )

    # GENERATED ALWAYS：tsvector 由 DB 根据 content 自动维护，

    # SQL 含义：给分块表 document_chunks 加一个 tsvector 类型列 content_tsv，它是生成列（generated column）：
    #   • GENERATED ALWAYS AS (表达式) STORED：该列不能手动写入，由数据库在 content 列变化时自动用 to_tsvector('chinese_zh', content) 计算并物理存储（STORED）。
    #   • to_tsvector(配置, 文本)：用前面建的配置对 content 做分词、归一化，得到全文检索用的词位向量。
    #   • 好处是应用层插入/更新 chunk 时无需自己维护这个字段，也不会出现漏同步导致的脏数据。
    # 应用代码插入 chunk 时不需要也不应当显式赋值，避免漏同步导致索引脏数据。
    op.execute(
        "ALTER TABLE document_chunks "
        "ADD COLUMN content_tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('chinese_zh', content)) STORED"
    )
    # GIN 索引：tsvector 全文检索的标配；@@ 操作符走它做倒排查找
    # SQL 含义：为 content_tsv 建 GIN（倒排）索引，命名 ix_<表>_<列>。此后用 content_tsv @@ to_tsquery('chinese_zh', ...) 做关键词全文检索时，查询优化器可以用这个 GIN 索引快速定位匹配的 chunk 行，而不必全表扫描。
    op.execute(
        "CREATE INDEX ix_document_chunks_content_tsv "
        "ON document_chunks USING GIN (content_tsv)"
    )

    # 混合检索调试元数据落库：sources / vector_rank / keyword_rank / *_score / rrf_score
    # 选 JSONB 而不是拆列，因为后续 reranker 章节还会继续往里加字段，schema 不稳定时
    # JSONB 一次到位；这些字段也不参与 SQL 过滤 / 聚合，没必要走列存
    # SQL 含义：给 answer_citations 表加一个可空的 JSONB 列 retrieval_meta。用于把混合检索的调试/元数据（sources、vector_rank、keyword_rank、各分数、rrf_score 等）以 JSON 形式存下来。选 JSONB 是因为这类字段不参与 SQL 过滤/聚合，且后续 reranker 还会继续加字段，schema 不稳定，JSONB 灵活。
    op.add_column(
        "answer_citations",
        sa.Column("retrieval_meta", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # 删除上一步加的 JSONB 列。
    op.drop_column("answer_citations", "retrieval_meta")
    # 删除 GIN 索引。
    op.execute("DROP INDEX IF EXISTS ix_document_chunks_content_tsv")
    # 删除生成列。
    op.execute("ALTER TABLE document_chunks DROP COLUMN IF EXISTS content_tsv")
    # 删除文本搜索配置。
    op.execute("DROP TEXT SEARCH CONFIGURATION IF EXISTS chinese_zh")
    # 删除 zhparser 扩展。如果第 ④ 条没把依赖它的文本搜索配置删掉，这里会因存在依赖对象而报错（PostgreSQL 默认 DROP EXTENSION 不级联），导致降级卡在这一步。
    op.execute("DROP EXTENSION IF EXISTS zhparser")
