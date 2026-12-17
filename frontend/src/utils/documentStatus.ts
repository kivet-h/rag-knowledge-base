/**
 * 状态映射
 */

import type { DocumentRead } from "@/client";

type DocumentStatus = DocumentRead["status"];

const TERMINAL_STATUSES: ReadonlySet<DocumentStatus> = new Set(["ready", "failed"]);

const STATUS_LABELS: Record<DocumentStatus, string> = {
    uploading: "上传中",
    parsing: "解析中",
    indexing: "索引中",
    ready: "已就绪",
    failed: "失败",
};

const STATUS_COLORS: Record<DocumentStatus, string> = {
    uploading: "blue",
    parsing: "cyan",
    indexing: "geekblue",
    ready: "green",
    failed: "red",
};

// 判断是否是文件上传终态（完成、失败）
export const isTerminalStatus = (status: DocumentStatus): boolean => {
    return TERMINAL_STATUSES.has(status);
};

export const getStatusLabel = (status: DocumentStatus): string => {
    return STATUS_LABELS[status];
};

export const getStatusColor = (status: DocumentStatus): string => {
    return STATUS_COLORS[status];
};
