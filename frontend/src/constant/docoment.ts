import type { DocumentRead } from "@/client/types.gen";

/**
 * 禁止删除的状态：与后端 DocumentService._DELETABLE_STATUSES 同步
 */
export const DELETABLE_STATUSES: ReadonlySet<DocumentRead["status"]> = new Set([
    "ready",
    "failed",
    "uploading",
]);

export const CHUNK_PAGE_SIZE = 20;
