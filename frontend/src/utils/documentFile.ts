/**
 * 文件 URL 工具
 */

const MARKDOWN_MIMES = new Set(["text/markdown", "text/x-markdown", "text/plain"]);

const PREVIEWABLE_MIMES = new Set([
    "application/pdf",
    "text/html",
    "application/xhtml+xml",
    ...MARKDOWN_MIMES,
]);

/** 获取从后端下载或预览文件的API地址 */
export const buildDocumentFileUrl = (
    documentId: string,
    options: { download?: boolean } = {},
): string => {
    // 通过 vite proxy / nginx 转发到后端，无需写绝对地址
    const param = options.download ? "1" : "0";
    return `/api/documents/${documentId}/file?download=${param}`;
};

/** 浏览器是否能内联预览该 mime 类型。DOCX 不行。 */
export const canPreviewInline = (mimeType: string): boolean => {
    return PREVIEWABLE_MIMES.has(mimeType);
};

/** mime 类型是否是 markdowm 类型 */
export const isMarkdownMime = (mimeType: string): boolean => {
    return MARKDOWN_MIMES.has(mimeType);
};

/** mime 类型是否是 pdf 类型 */
export const isPdfMime = (mimeType: string): boolean => {
    return mimeType === "application/pdf";
};

/** mime 类型是否是 html 类型 */
export const isHtmlMime = (mimeType: string): boolean => {
    return mimeType === "text/html" || mimeType === "application/xhtml+xml";
};

/**
 * 格式化文件大小展示
 * @param size 文件大小（字节）
 * @returns 格式化后的大小字符串
 * @example
 * formatSize(1024) // "1024 B"
 * formatSize(1024 * 1024) // "1.00 KB"
 * formatSize(1024 * 1024 * 1024) // "1.00 MB"
 */
export const formatSize = (size: number): string => {
    if (size < 1024) return `${size} B`;
    if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
    return `${(size / 1024 / 1024).toFixed(2)} MB`;
};
