import { message } from 'antd'
import { client } from '@/client/client.gen'
import { formatApiError } from '@/utils/errors'

client.setConfig({
    baseUrl: '', // baseUrl 设为空字符串，因为 Vite 的 proxy 已经把 /api 请求转发到后端了
    throwOnError: true,
})

client.interceptors.response.use(async (response) => {
    if (!response.ok) {
        message.error(await formatApiError(response))
    }
    return response
})