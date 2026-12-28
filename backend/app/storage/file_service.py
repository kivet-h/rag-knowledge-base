from app.core.logging import get_logger
from app.storage.cos_client import CosClient, get_cos_client
from qcloud_cos.cos_exception import CosClientError, CosServiceError

logger = get_logger(__name__)


class FileService:
    """业务层：文档与 COS 相关操作

    作用：
    对 CosClient 的外层封装，从这里面向业务提供接口，提高项目扩展性。
    如果让业务代码直接调 `CosClient`，它就必须知道 object key 怎么拼、异常要不要吞、删失败要不要抛；
    `FileService` 把这些 “业务惯例” 收进来，只对外暴露 `upload / download / delete` 三个语义明确的方法，将来换 OSS 或 S3 也只动这一层。

    功能列表：
    - upload：上传字节流到指定object key。同名覆盖
    - download: 读取 object 全部字节(**下载并把流读成 bytes**)
    - delete: 删除指定 key 的 object。腾讯云 SDK 删除不存在的 key 不会抛 404，天然幂等”
    """

    def __init__(self, cos: CosClient | None = None) -> None:
        self._cos = cos or get_cos_client()  # 支持注入，默认取单例

    @property
    def bucket(self) -> str:
        return self._cos.bucket

    @property
    def region(self) -> str:
        return self._cos.region

    @staticmethod
    def build_object_key(file_hash: str, suffix: str) -> str:
        # 用 file_hash 作为 key 天然幂等：同文件多次上传命中同一 object
        # suffix 保留原扩展名，方便在 COS 控制台直接点开预览
        # 用 `@staticmethod` 是因为它不依赖实例状态 ——`self._cos`、`self.bucket` 一个都没用到。这带来的实际好处是：哪怕 COS 还没初始化，也能单独测这个方法。
        return f"document/{file_hash}{suffix}"

    async def upload(
        self, *, content: bytes, file_hash: str, suffix: str, mime_type: str
    ) -> str:
        """上传字节流到指定object key。同名覆盖"""
        key = self.build_object_key(file_hash=file_hash, suffix=suffix)
        await self._cos.put_object(key=key, body=content, content_type=mime_type)
        return key

    async def download(self, object_key: str) -> bytes:
        """读取 object 全部字节(**下载并把流读成 bytes**)"""
        return await self._cos.get_object(key=object_key)

    async def delete(self, object_key: str) -> None:
        """删除指定 key 的 object。腾讯云 SDK 删除不存在的 key 不会抛 404，天然幂等”

        失败仅打 warning 不重抛：调用方（DocumentService.delete）已经先把 DB 行删掉，再删 COS。
        如果 COS 这步抛异常并让请求返回 500，用户界面上就是 “删除失败”，但数据库记录其实已经没了 —— 用户会再点一次删除，这时按 id 查不到记录，报 404，体验彻底混乱。
        所以这里选择 “尽力而为”：删不掉就算了，留个孤儿对象，靠日志和后续清理任务兜。
        """
        try:
            await self._cos.delete_object(object_key)
        except (CosClientError, CosServiceError) as exc:
            logger.warning("cos delete failed: key=%s, err=%s", object_key, exc)


def get_file_service() -> FileService:
    """模块级工厂
    每次调用都新建一个 `FileService` 实例 —— 但这不浪费，因为重量级资源（COS 连接）在 `CosClient` 里，而 `CosClient` 是 `get_cos_client()` 的单例，`FileService` 自己只是薄薄一层壳，创建成本近乎零。所以这里不需要再套一层单例。
    """
    return FileService()
