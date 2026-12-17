import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
    Alert,
    Button,
    Card,
    Descriptions,
    Modal,
    Popconfirm,
    Skeleton,
    Space,
    Tag,
    Typography,
    message,
} from "antd";
import {
    ArrowLeftOutlined,
    DeleteOutlined,
    DownloadOutlined,
    EyeOutlined,
    RedoOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
    deleteDocument,
    getDocument,
    getDocumentChunk,
    listDocumentChunks,
    retryDocument,
} from "@/client/sdk.gen";
import { getStatusColor, getStatusLabel, isTerminalStatus } from "@/utils/documentStatus";
import { buildDocumentFileUrl, canPreviewInline, formatSize } from "@/utils/documentFile";
import { CHUNK_PAGE_SIZE, DELETABLE_STATUSES } from "@/constant/document";
import { ChunkDetailBody, ChunksSection, PreviewArea } from "./components";

const { Title } = Typography;

/**
 * 文档详情页
 */
const DocumentDetailPage = () => {
    const { id = "" } = useParams<{ id: string }>();

    const navigate = useNavigate();
    const queryClient = useQueryClient();

    const [chunkPage, setChunkPage] = useState(1);
    const [activeChunkId, setActiveChunkId] = useState<string | null>(null);

    /** 根据 document_id 获取文档信息 */
    const docQuery = useQuery({
        queryKey: ["documents", "detail", id],
        queryFn: async () => {
            const res = await getDocument({ path: { document_id: id } });
            return res.data!;
        },
        enabled: !!id,
        refetchInterval: (q) => {
            const data = q.state.data;
            if (!data) return false;
            return isTerminalStatus(data.status) ? false : 3000;
        },
    });
    const doc = docQuery.data;

    /** 获取某个文档的所有 chunk 列表 */
    const chunksQuery = useQuery({
        queryKey: ["documents", "detail", id, "chunks", chunkPage],
        queryFn: async () => {
            const res = await listDocumentChunks({
                path: { document_id: id },
                query: { page: chunkPage, page_size: CHUNK_PAGE_SIZE },
            });
            return res.data!;
        },
        // 仅 ready 时拉取；非 ready 状态下也没有完整 chunks
        enabled: !!id && doc?.status === "ready",
    });

    /** 获取指定文档下某一条 chunk */
    const chunkDetailQuery = useQuery({
        queryKey: ["documents", "detail", id, "chunk", activeChunkId],
        queryFn: async () => {
            const res = await getDocumentChunk({
                path: { document_id: id, chunk_id: activeChunkId! },
            });
            return res.data!;
        },
        enabled: !!activeChunkId,
    });

    /** 重新触发 ingest */
    const retryMutation = useMutation({
        mutationFn: async () => {
            const res = await retryDocument({ path: { document_id: id } });
            return res.data!;
        },
        onSuccess: () => {
            message.success("已重新提交解析");
            queryClient.invalidateQueries({ queryKey: ["documents"] });
        },
    });

    /** 根据 document_id 删除文档信息 */
    const deleteMutation = useMutation({
        mutationFn: async () => {
            await deleteDocument({ path: { document_id: id } });
        },
        onSuccess: () => {
            message.success("文档已删除");
            queryClient.invalidateQueries({ queryKey: ["documents"] });
            navigate("/documents");
        },
    });

    const previewUrl = useMemo(() => buildDocumentFileUrl(id, { download: false }), [id]);
    const downloadUrl = useMemo(() => buildDocumentFileUrl(id, { download: true }), [id]);

    if (docQuery.isLoading) return <Skeleton active />;

    if (!doc) return null;

    const canDelete = DELETABLE_STATUSES.has(doc.status);
    const canRetry = doc.status === "failed";
    const supportsInlinePreview = canPreviewInline(doc.mime_type);

    return (
        <div>
            <Space style={{ marginBottom: 16 }} wrap>
                <Link to="/documents">
                    <Button icon={<ArrowLeftOutlined />}>返回文档列表</Button>
                </Link>
                <Button
                    icon={<DownloadOutlined />}
                    href={downloadUrl}
                    target="_blank"
                    rel="noreferrer"
                >
                    下载
                </Button>
                {supportsInlinePreview ? (
                    <Button
                        icon={<EyeOutlined />}
                        href={previewUrl}
                        target="_blank"
                        rel="noreferrer"
                    >
                        新窗口打开
                    </Button>
                ) : null}
                {canRetry ? (
                    <Button
                        icon={<RedoOutlined />}
                        loading={retryMutation.isPending}
                        onClick={() => retryMutation.mutate()}
                    >
                        重试解析
                    </Button>
                ) : null}
                <Popconfirm
                    title="确认删除该文档？"
                    description="将同时删除文档内容、所有切片以及云端原文件，无法恢复。"
                    okText="删除"
                    okButtonProps={{ danger: true }}
                    cancelText="取消"
                    disabled={!canDelete}
                    onConfirm={() => deleteMutation.mutate()}
                >
                    <Button
                        danger
                        icon={<DeleteOutlined />}
                        disabled={!canDelete}
                        loading={deleteMutation.isPending}
                    >
                        删除
                    </Button>
                </Popconfirm>
            </Space>
            <Title level={3} style={{ marginBottom: 16 }}>
                {doc.name}
            </Title>
            {doc.status === "failed" && doc.error_message ? (
                <Alert
                    type="error"
                    message="入库失败"
                    description={doc.error_message}
                    showIcon
                    style={{ marginBottom: 16 }}
                />
            ) : null}
            <Descriptions bordered column={1} size="middle" style={{ marginBottom: 24 }}>
                <Descriptions.Item label="状态">
                    <Tag color={getStatusColor(doc.status)}>{getStatusLabel(doc.status)}</Tag>
                </Descriptions.Item>
                <Descriptions.Item label="ID">{doc.id}</Descriptions.Item>
                <Descriptions.Item label="文件 hash">{doc.file_hash}</Descriptions.Item>
                <Descriptions.Item label="MIME 类型">{doc.mime_type}</Descriptions.Item>
                <Descriptions.Item label="大小">{formatSize(doc.size)}</Descriptions.Item>
                <Descriptions.Item label="上传时间">
                    {new Date(doc.created_at).toLocaleString("zh-CN")}
                </Descriptions.Item>
                <Descriptions.Item label="更新时间">
                    {new Date(doc.updated_at).toLocaleString("zh-CN")}
                </Descriptions.Item>
            </Descriptions>

            <Card title="原文预览" style={{ marginBottom: 24 }}>
                <PreviewArea mimeType={doc.mime_type} previewUrl={previewUrl} />
            </Card>

            <Card title="切分结果">
                <ChunksSection
                    docStatus={doc.status}
                    chunksQuery={chunksQuery}
                    page={chunkPage}
                    onPageChange={setChunkPage}
                    onPickChunk={setActiveChunkId}
                />
            </Card>

            <Modal
                title="Chunk 完整内容"
                open={!!activeChunkId}
                onCancel={() => setActiveChunkId(null)}
                footer={null}
                width={720}
            >
                {chunkDetailQuery.isLoading ? (
                    <Skeleton active />
                ) : chunkDetailQuery.data ? (
                    <ChunkDetailBody chunk={chunkDetailQuery.data} />
                ) : null}
            </Modal>
        </div>
    );
};

export default DocumentDetailPage;
