import { Space, Tag, Typography } from "antd";
import type { DocumentChunkDetail } from "@/client/types.gen";

const { Text, Paragraph } = Typography;

const ChunkDetailBody = ({ chunk }: { chunk: DocumentChunkDetail }) => {
    return (
        <>
            <Space wrap style={{ marginBottom: 12 }}>
                <Text strong>#{chunk.chunk_index}</Text>
                {chunk.page_no != null ? <Tag color="blue">第 {chunk.page_no} 页</Tag> : null}
                <Tag>字符数 {chunk.char_count}</Tag>
                <Text type="secondary" code>
                    {chunk.chunk_hash}
                </Text>
            </Space>
            {chunk.section_path ? (
                <Paragraph type="secondary">{chunk.section_path}</Paragraph>
            ) : null}
            <pre
                style={{
                    background: "#fafafa",
                    border: "1px solid #f0f0f0",
                    padding: 12,
                    maxHeight: 480,
                    overflow: "auto",
                    whiteSpace: "pre-wrap",
                    wordBreak: "break-word",
                }}
            >
                {chunk.content}
            </pre>
        </>
    );
};

export default ChunkDetailBody;
