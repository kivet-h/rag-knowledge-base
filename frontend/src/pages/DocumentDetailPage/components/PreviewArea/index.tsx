import { Alert } from "antd";
import { isHtmlMime, isMarkdownMime, isPdfMime } from "@/utils/documentFile";
import MarkdownPreview from "../MarkdownPreview";

const PreviewArea = ({ mimeType, previewUrl }: { mimeType: string; previewUrl: string }) => {
    if (isPdfMime(mimeType) || isHtmlMime(mimeType)) {
        return (
            <iframe
                title="document-preview"
                src={previewUrl}
                style={{ width: "100%", height: 600, border: "1px solid #f0f0f0" }}
            />
        );
    }

    if (isMarkdownMime(mimeType)) {
        return <MarkdownPreview key={previewUrl} url={previewUrl} />;
    }

    return (
        <Alert
            type="info"
            showIcon
            message="该格式不支持内联预览"
            description="DOCX 等富文本格式请下载后用本地编辑器查看。"
        />
    );
};

export default PreviewArea;
