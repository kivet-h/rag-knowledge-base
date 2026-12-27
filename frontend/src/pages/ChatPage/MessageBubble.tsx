import { useMemo, useRef } from "react";
import { Alert, Avatar, Spin, Typography } from "antd";
import { RobotOutlined, UserOutlined } from "@ant-design/icons";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AgentStepsPanel, gfmComponents, QueryRoutePanel } from "@/components";
import { CitationList } from "@/components";
import type { CitationListHandle } from "@/components/CitationList";
import type { UiMessage } from ".";

const { Text } = Typography;

interface MessageBubbleProps {
    message: UiMessage;
}

const CITATION_HASH_PREFIX = "#cite-";
/** 把答案里的引用编号 `[N]` 改写成 markdown hash 链接，交给下方 CitationList 处理点击。
 *
 * 严格只匹配纯 `[N]`（不含反引号、不含尖括号），格式由后端 prompt 强约束。
 * 链接文本用 `[[N]](url)` 这种"成对方括号嵌套"形式 CommonMark 解析最稳定。
 */
const linkifyCitations = (content: string, maxIndex: number, messageId: string): string => {
    if (maxIndex <= 0) return content;
    return content.replace(/\[(\d+)\]/g, (raw, num: string) => {
        const n = Number(num);
        if (n < 1 || n > maxIndex) return raw;
        return `[[${n}]](${CITATION_HASH_PREFIX}${messageId}-${n})`;
    });
};

const createMarkdownComponents = (onCitationClick: (n: number) => void) => {
    return {
        a: (props: React.ComponentProps<"a">) => {
            const href = props.href ?? "";
            if (href.startsWith(CITATION_HASH_PREFIX)) {
                // 引用编号锚点：拦截默认跳转，转交给 CitationList 展开 + 滚动
                const n = Number(href.split("-").pop());
                return (
                    <a
                        {...props}
                        href={href}
                        onClick={(e) => {
                            e.preventDefault();
                            if (Number.isFinite(n)) onCitationClick(n);
                        }}
                    />
                );
            }
            return <a {...props} target="_blank" rel="noreferrer" />;
        },
        // 给 GFM 表格和 inline code 增加基础样式
        ...gfmComponents,
    };
};

const MessageBubble = ({ message }: MessageBubbleProps) => {
    const isUser = message.role === "user";

    const citationRef = useRef<CitationListHandle>(null);

    const components = useMemo(() => createMarkdownComponents((n) => citationRef.current?.expandAndScroll(n)), []);

    const renderedContent = useMemo(
        () => linkifyCitations(message.content, message.citations.length, message.id),
        [message.content, message.citations.length, message.id],
    );

    return (
        <div
            style={{
                display: "flex",
                gap: 12,
                marginBottom: 24,
                flexDirection: isUser ? "row-reverse" : "row",
            }}
        >
            <Avatar
                icon={isUser ? <UserOutlined /> : <RobotOutlined />}
                style={{ background: isUser ? "#1677ff" : "#52c41a", flexShrink: 0 }}
            />
            <div
                style={{
                    maxWidth: "78%",
                    background: isUser ? "#e6f4ff" : "#f6f6f6",
                    padding: "12px 16px",
                    borderRadius: 8,
                }}
            >
                {message.error ? <Alert type="error" message={message.error} style={{ marginBottom: 8 }} /> : null}
                {message.content ? (
                    isUser ? (
                        <Text style={{ whiteSpace: "pre-wrap" }}>{message.content}</Text>
                    ) : (
                        <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
                            {renderedContent}
                        </ReactMarkdown>
                    )
                ) : message.status === "streaming" ? (
                    <Text type="secondary">
                        <Spin size="small" /> 正在思考...
                    </Text>
                ) : null}
                {!isUser && message.queryRoute ? <QueryRoutePanel queryRoute={message.queryRoute} /> : null}
                {!isUser && message.agentSteps && message.agentSteps.length > 0 ? (
                    <AgentStepsPanel steps={message.agentSteps} />
                ) : null}
                {!isUser && message.citations.length > 0 ? (
                    <CitationList ref={citationRef} citations={message.citations} messageId={message.id} />
                ) : null}
            </div>
        </div>
    );
};

export default MessageBubble;
