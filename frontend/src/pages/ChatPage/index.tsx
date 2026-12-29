import { useEffect, useMemo, useRef, useState } from "react";
import { Button, Empty, Input, Space, Spin, Typography, message as antdMessage } from "antd";
import { PlusOutlined, SendOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createConversation, getConversation } from "@/client/sdk.gen";
import type { AgentStep, CitationRead, MessageRead, QueryRouteRead } from "@/client/types.gen";
import { streamChat, type ChatStreamEvent } from "@/api/chatStream";
import { formatApiError } from "@/utils/errors";
import MessageBubble from "./MessageBubble";

const { Title, Paragraph } = Typography;
const { TextArea } = Input;

const STORAGE_KEY = "rag.chat.conversation_id";

type AssistantStatus = "streaming" | "done" | "error";

export interface UiMessage {
    id: string;
    role: "user" | "assistant";
    content: string;
    citations: CitationRead[];
    queryRoute?: QueryRouteRead | null;
    agentSteps?: AgentStep[] | null;
    status?: AssistantStatus;
    error?: string | null;
}

const fromServerMessage = (m: MessageRead): UiMessage => {
    return {
        id: m.id,
        role: m.role === "assistant" ? "assistant" : "user",
        content: m.content,
        citations: m.citations ?? [],
        queryRoute: m.query_route ?? null,
        agentSteps: m.agent_steps ?? null,
        status: "done",
    };
};

const ChatPage = () => {
    const queryClient = useQueryClient();

    const [conversationId, setConversationId] = useState<string | null>(() => localStorage.getItem(STORAGE_KEY));
    const [draft, setDraft] = useState("");
    // 流式过程中的临时消息（只放在前端 state，结束后由历史接口回填正式 id）
    const [pendingMessages, setPendingMessages] = useState<UiMessage[]>([]);
    const [isStreaming, setIsStreaming] = useState(false);
    const abortRef = useRef<AbortController | null>(null);
    const scrollRef = useRef<HTMLDivElement>(null);

    // 创建会话：第一次进入页面 / 点"新建对话"时调用
    const createMutation = useMutation({
        mutationFn: async () => {
            const res = await createConversation({ body: { title: "新对话" } });
            return res.data!;
        },
        onSuccess: (conversation) => {
            localStorage.setItem(STORAGE_KEY, conversation.id);
            setConversationId(conversation.id);
            setPendingMessages([]);
            queryClient.removeQueries({ queryKey: ["conversation"] });
        },
    });

    // 没有 conversation_id 时自动创建一个
    useEffect(() => {
        if (!conversationId && !createMutation.isPending) {
            createMutation.mutate();
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [conversationId]);

    // 拉取历史消息
    const historyQuery = useQuery({
        queryKey: ["conversation", conversationId],
        queryFn: async () => {
            const res = await getConversation({ path: { conversation_id: conversationId! } });
            return res.data!;
        },
        enabled: Boolean(conversationId),
    });

    // 历史消息变化 / 新对话切换 → 清空 pending（已并入历史）
    useEffect(() => {
        if (historyQuery.data) {
            setPendingMessages([]);
        }
    }, [historyQuery.data]);

    const allMessages = useMemo<UiMessage[]>(() => {
        const history = (historyQuery.data?.messages ?? []).map(fromServerMessage);
        return [...history, ...pendingMessages];
    }, [historyQuery.data, pendingMessages]);

    // 自动滚到底部
    useEffect(() => {
        scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
    }, [allMessages]);

    // 组件卸载或新建对话时取消进行中的请求
    useEffect(() => {
        return () => {
            abortRef.current?.abort();
        };
    }, []);

    /** 新建对话 */
    const handleNewConversation = () => {
        abortRef.current?.abort();
        createMutation.mutate();
    };

    const updateAssistant = (updater: (prev: UiMessage) => UiMessage) => {
        setPendingMessages((prev) => {
            if (prev.length === 0) return prev;
            const lastIdx = prev.length - 1;
            const last = prev[lastIdx];
            if (!last) return prev;
            const next = prev.slice();
            next[lastIdx] = updater(last);
            return next;
        });
    };

    const handleSend = async () => {
        const question = draft.trim();
        if (!question || !conversationId || isStreaming) return;
        setDraft("");
        const userMsg: UiMessage = {
            id: `local-user-${Date.now()}`,
            role: "user",
            content: question,
            citations: [],
            status: "done",
        };
        const assistantMsg: UiMessage = {
            id: `local-assistant-${Date.now()}`,
            role: "assistant",
            content: "",
            citations: [],
            status: "streaming",
        };
        setPendingMessages((prev) => [...prev, userMsg, assistantMsg]);
        setIsStreaming(true);
        const ctrl = new AbortController();
        abortRef.current = ctrl;
        try {
            await streamChat({
                conversationId,
                question,
                signal: ctrl.signal,
                onEvent: (event: ChatStreamEvent) => {
                    switch (event.type) {
                        case "start":
                            break;
                        case "query_route":
                            updateAssistant((prev) => ({ ...prev, queryRoute: event.queryRoute }));
                            break;
                        case "agent_steps":
                            updateAssistant((prev) => ({ ...prev, agentSteps: event.steps }));
                            break;
                        case "citations":
                            updateAssistant((prev) => ({ ...prev, citations: event.citations }));
                            break;
                        case "token":
                            updateAssistant((prev) => ({ ...prev, content: prev.content + event.delta }));
                            break;
                        case "end":
                            updateAssistant((prev) => ({ ...prev, status: "done" }));
                            break;
                        case "error":
                            updateAssistant((prev) => ({ ...prev, status: "error", error: event.message }));
                            break;
                    }
                },
            });
            // 流正常结束 → 用后端历史替换前端 pending
            await queryClient.invalidateQueries({ queryKey: ["conversation", conversationId] });
        } catch (err) {
            const fallback = err instanceof Response ? await formatApiError(err) : (err as Error).message;
            updateAssistant((prev) => ({
                ...prev,
                status: "error",
                error: fallback || "请求失败",
            }));
            antdMessage.error(fallback || "问答请求失败");
        } finally {
            setIsStreaming(false);
            abortRef.current = null;
        }
    };

    const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
        // Shift+Enter 换行；Enter 发送
        if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            handleSend();
        }
    };

    return (
        <div style={{ display: "flex", flexDirection: "column", height: "calc(100vh - 160px)" }}>
            <Space style={{ marginBottom: 12, justifyContent: "space-between", display: "flex" }}>
                <div>
                    <Title level={3} style={{ marginBottom: 0 }}>
                        知识库问答
                    </Title>
                    <Paragraph type="secondary" style={{ marginBottom: 0 }}>
                        基于已上传文档进行检索增强问答，引用来源可点击跳转原文档。
                    </Paragraph>
                </div>
                <Button icon={<PlusOutlined />} onClick={handleNewConversation} disabled={isStreaming}>
                    新建对话
                </Button>
            </Space>
            <div
                ref={scrollRef}
                style={{
                    flex: 1,
                    overflowY: "auto",
                    background: "#fff",
                    padding: 24,
                    borderRadius: 8,
                    border: "1px solid #f0f0f0",
                }}
            >
                {historyQuery.isLoading ? (
                    <Spin />
                ) : allMessages.length === 0 ? (
                    <Empty description="还没有问题，在下方输入开始提问" />
                ) : (
                    allMessages.map((msg) => <MessageBubble key={msg.id} message={msg} />)
                )}
            </div>
            <div style={{ marginTop: 12, display: "flex", gap: 8 }}>
                <TextArea
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={handleKeyDown}
                    placeholder="输入你的问题，按 Enter 发送，Shift+Enter 换行"
                    autoSize={{ minRows: 2, maxRows: 6 }}
                    disabled={!conversationId || isStreaming}
                />
                <Button
                    type="primary"
                    icon={<SendOutlined />}
                    onClick={handleSend}
                    loading={isStreaming}
                    disabled={!conversationId || !draft.trim()}
                >
                    发送
                </Button>
            </div>
        </div>
    );
};

export default ChatPage;
