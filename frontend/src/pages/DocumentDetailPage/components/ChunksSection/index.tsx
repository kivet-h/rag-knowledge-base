import { Empty, List, Pagination, Skeleton, Space, Statistic, Tag, Typography } from "antd";

import type { DocumentChunkRead, DocumentRead } from "@/client/types.gen";
import { CHUNK_PAGE_SIZE } from "@/constant/document";

const { Text, Paragraph } = Typography;

interface ChunksQueryResult {
    isLoading: boolean;
    data:
        | {
              items: DocumentChunkRead[];
              total: number;
              stats?: {
                  total: number;
                  avg_length: number;
                  min_length: number;
                  max_length: number;
              } | null;
          }
        | undefined;
}

const ChunksSection = ({
    docStatus,
    chunksQuery,
    page,
    onPageChange,
    onPickChunk,
}: {
    docStatus: DocumentRead["status"];
    chunksQuery: ChunksQueryResult;
    page: number;
    onPageChange: (p: number) => void;
    onPickChunk: (id: string) => void;
}) => {
    if (docStatus !== "ready") {
        return <Empty description="等待入库完成后展示切分结果" />;
    }
    if (chunksQuery.isLoading || !chunksQuery.data) {
        return <Skeleton active />;
    }
    const { items, total, stats } = chunksQuery.data;
    if (total === 0) {
        return <Empty description="没有 chunk" />;
    }
    return (
        <>
            {stats ? (
                <Space size="large" style={{ marginBottom: 16 }} wrap>
                    <Statistic title="切片总数" value={stats.total} />
                    <Statistic title="平均字符数" value={stats.avg_length} />
                    <Statistic title="最短" value={stats.min_length} />
                    <Statistic title="最长" value={stats.max_length} />
                </Space>
            ) : null}
            <List<DocumentChunkRead>
                dataSource={items}
                bordered
                renderItem={(chunk) => (
                    <List.Item style={{ cursor: "pointer" }} onClick={() => onPickChunk(chunk.id)}>
                        <List.Item.Meta
                            title={
                                <Space wrap>
                                    <Text strong>#{chunk.chunk_index}</Text>
                                    {chunk.page_no != null ? (
                                        <Tag color="blue">第 {chunk.page_no} 页</Tag>
                                    ) : null}
                                    {chunk.section_path ? (
                                        <Text type="secondary" ellipsis style={{ maxWidth: 320 }}>
                                            {chunk.section_path}
                                        </Text>
                                    ) : null}
                                    <Tag>字符数 {chunk.char_count}</Tag>
                                    <Text type="secondary" code>
                                        {chunk.chunk_hash.slice(0, 8)}
                                    </Text>
                                </Space>
                            }
                            description={
                                <Paragraph
                                    type="secondary"
                                    style={{ marginBottom: 0, whiteSpace: "pre-wrap" }}
                                >
                                    {chunk.content_excerpt}
                                </Paragraph>
                            }
                        />
                    </List.Item>
                )}
            />
            <Pagination
                style={{ marginTop: 16, textAlign: "right" }}
                align="end"
                current={page}
                pageSize={CHUNK_PAGE_SIZE}
                total={total}
                showSizeChanger={false}
                onChange={onPageChange}
            />
        </>
    );
};

export default ChunksSection;
