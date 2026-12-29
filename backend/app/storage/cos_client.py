"""腾讯云 COS 客户端封装"""

import asyncio

from app.core.config import settings
from app.core.exceptions import ConfigurationError
from app.core.logging import get_logger
from qcloud_cos import CosConfig, CosS3Client
from qcloud_cos.cos_exception import CosClientError, CosServiceError

logger = get_logger(__name__)


class CosClient:
    """COS 数据访问层：代码与 COS 库之间的操作

    功能列表：
    - ping：通过 head_bucket 验证凭据和桶可达性
    - put_object：上传字节流到指定object key。同名覆盖
    - get_object：读取 object 全部字节(**下载并把流读成 bytes**)
    - delete_object：删除指定 key 的 object。腾讯云 SDK 删除不存在的 key 不会抛 404，天然幂等”
    """

    def __init__(self) -> None:
        if not settings.cos_configured:
            raise ConfigurationError("腾讯云 COS 未配置，请在 .env 中配置 COS_* 变量")

        config = CosConfig(
            Region=settings.cos_region,
            SecretId=settings.cos_secret_id,
            SecretKey=settings.cos_secret_key,
        )
        self._client = CosS3Client(config)
        self._bucket = settings.cos_bucket

    @property
    def bucket(self) -> str:
        return self._bucket

    @property
    def region(self) -> str:
        return settings.cos_region

    async def ping(self) -> bool:
        """通过 head_bucket 验证凭据和桶可达性"""
        try:
            await asyncio.to_thread(self._client.head_bucket, Bucket=self._bucket)
            return True
        except (CosClientError, CosServiceError) as exc:
            logger.warning("COS ping failed: %s", exc)
            return False

    async def put_object(self, *, key: str, body: bytes, content_type: str) -> None:
        """上传字节流到指定object key。同名覆盖
        `self._client.put_object` 是 `cos-python-sdk-v5` 里一个**同步阻塞**的函数，内部会走网络、可能卡几百毫秒。
        如果直接 `await` 它（其实根本 await 不了），或者直接在 `async def` 里裸调，当前这个 worker 的事件循环就被占住了，所有并发请求一起等着。
        `asyncio.to_thread(...)` 把它丢到线程池里跑，事件循环立刻空出来去处理别的请求，跑完再把结果交回来。
        """
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=body,
            ContentType=content_type,
        )

    async def get_object(self, key: str) -> bytes:
        """读取 object 全部字节(**下载并把流读成 bytes**)
        为什么会多一层？
        因为要「在同步世界里做两件事」：调 SDK 拿到响应，再把响应里的 body 读成 bytes。
        这两步都必须在线程里完成，所以需要把这两步一起包成一个内部函数 _read，整体交给 to_thread，而不是 to_thread 调 SDK、回来再 .read()—— 后者那一步 .read() 同样是阻塞 IO，照样会卡事件循环。
        """

        def _read() -> bytes:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            # SDK 返回的 Body 是流式对象，get_raw_stream 拿到原始 stream
            return response["Body"].get_raw_stream().read()

        return await asyncio.to_thread(_read)

    async def delete_object(self, key: str) -> None:
        """删除指定 key 的 object。腾讯云 SDK 删除不存在的 key 不会抛 404，天然幂等”"""
        await asyncio.to_thread(
            self._client.delete_object, Bucket=self._bucket, Key=key
        )


_cos_client: CosClient | None = None


def get_cos_client() -> CosClient:
    """惰性构造：未配置时直接抛 ConfigurationError, 由全局错误处理器转503"""
    global _cos_client
    if _cos_client is None:
        _cos_client = CosClient()
    return _cos_client
