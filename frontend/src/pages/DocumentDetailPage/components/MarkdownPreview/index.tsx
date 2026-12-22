import ReactMarkdown from "react-markdown";
import { useState, useEffect } from "react";
import { Alert, Skeleton } from "antd";
import remarkGfm from "remark-gfm";
import { gfmComponents } from "@/components";

/**
 * 预览 Markdown 文件
 * @param param0.url Markdown 文件的 URL
 */
const MarkdownPreview = ({ url }: { url: string }) => {
    const [content, setContent] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let cancelled = false;
        fetch(url)
            .then(async (r) => {
                if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
                return r.text();
            })
            .then((text) => {
                if (!cancelled) setContent(text);
            })
            .catch((e: Error) => {
                if (!cancelled) setError(e.message);
            });
        return () => {
            cancelled = true;
        };
    }, [url]);

    if (error) return <Alert type="error" message="加载 Markdown 失败" description={error} />;

    if (content === null) return <Skeleton active />;

    return (
        <div style={{ padding: 16, maxHeight: 600, overflow: "auto" }}>
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={gfmComponents}>
                {content}
            </ReactMarkdown>
        </div>
    );
};

export default MarkdownPreview;
