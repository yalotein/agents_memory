import { apiJson } from './client'

export type TagInfo = {
  id: string
  name: string
  color: string
  documentCount: number
}

function colorFromString(input: string): string {
  let hash = 0
  for (let i = 0; i < input.length; i++) hash = (hash * 31 + input.charCodeAt(i)) | 0
  const hue = Math.abs(hash) % 360
  return `hsl(${hue} 70% 50%)`
}

function mapTagName(name: string): TagInfo {
  return { id: name, name, color: colorFromString(name), documentCount: 0 }
}

/**
 * 标题: getTags - 聚合当前用户可访问知识库的 tag 列表（Vue 迁移版）
 *
 * Calls:
 *  - POST /v1/kb/list
 *  - GET /v1/kb/tags?kb_ids=...
 */
export async function getTags(): Promise<TagInfo[]> {
  const kbList = await apiJson<{ kbs: Array<{ id: string }> }>('/kb/list?page=1&page_size=1000', {
    method: 'POST',
    body: JSON.stringify({}),
  })
  const kbIds = ((kbList as any)?.kbs ?? [])
    .map((kb: any) => kb?.id)
    .filter(Boolean)
    .join(',')
  if (!kbIds) return []
  const tags = await apiJson<string[]>(`/kb/tags?kb_ids=${encodeURIComponent(kbIds)}`)
  return (tags || []).map(mapTagName)
}







