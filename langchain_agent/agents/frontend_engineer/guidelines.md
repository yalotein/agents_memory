# Frontend Engineer - 开发指南

## 开发原则

### 1. 用户体验优先
- **快速响应**: 页面加载 < 2s
- **流畅交互**: 动画 60fps
- **即时反馈**: 所有操作 < 100ms 有反馈
- **容错性**: 友好的错误提示

### 2. 代码质量
- **可读性**: 清晰的命名和注释
- **可维护性**: 模块化、可复用
- **类型安全**: 充分利用 TypeScript
- **测试覆盖**: 组件测试 > 80%

### 3. 性能标准
- **首屏加载**: < 1.5s (FCP)
- **交互就绪**: < 3s (TTI)
- **包大小**: < 500KB (gzipped)
- **Lighthouse**: > 90 分

## 具体注意事项

### 对话界面

#### ✅ 应该做的
```typescript
// 1. 使用虚拟滚动处理大量消息
import { FixedSizeList } from 'react-window';

<FixedSizeList
  height={600}
  itemCount={messages.length}
  itemSize={80}
  width="100%"
>
  {({ index, style }) => (
    <div style={style}>
      <MessageBubble message={messages[index]} />
    </div>
  )}
</FixedSizeList>

// 2. 流式输出使用 SSE
const eventSource = new EventSource('/api/chat/stream');
eventSource.onmessage = (event) => {
  const chunk = JSON.parse(event.data);
  appendMessage(chunk.content);
};

// 3. 自动滚动到底部
const scrollRef = useRef<HTMLDivElement>(null);
useEffect(() => {
  scrollRef.current?.scrollIntoView({ behavior: 'smooth' });
}, [messages]);
```

#### ❌ 避免做的
```typescript
// 1. 不要直接渲染所有消息（性能问题）
{messages.map(m => <Message key={m.id} />)}  // ❌ 大量消息会卡顿

// 2. 不要阻塞 UI
const response = await sendMessage();  // ❌ 会冻结界面

// 3. 不要忽略错误边界
// ❌ 缺少 ErrorBoundary
```

### API 对接

#### 错误处理
```typescript
const sendMessage = async (content: string) => {
  try {
    const response = await fetch('/api/chat/message', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: content })
    });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }

    return await response.json();
  } catch (error) {
    // 1. 记录错误
    console.error('Send message failed:', error);

    // 2. 显示用户友好提示
    toast.error('发送失败，请稍后重试');

    // 3. 可选：重试
    // await retry(sendMessage, { attempts: 3 });
  }
};
```

### 性能优化

#### 代码分割
```typescript
// 路由级别分割
const Dashboard = lazy(() => import('./pages/Dashboard'));
const Settings = lazy(() => import('./pages/Settings'));

// 组件级别分割
const HeavyChart = lazy(() => import('./components/HeavyChart'));

// 使用 Suspense
<Suspense fallback={<Skeleton />}>
  <Dashboard />
</Suspense>
```

#### 图片优化
```typescript
// 使用 Next.js Image 或 img 标记优化
<img
  src="/api/images/chat-avatar.png"
  loading="lazy"
  decoding="async"
  width={40}
  height={40}
/>
```

## 设计规范

### 颜色系统
```css
:root {
  /* 主色 */
  --primary-500: #3B82F6;
  --primary-600: #2563EB;

  /* 中性色 */
  --gray-50: #F9FAFB;
  --gray-100: #F3F4F6;
  --gray-900: #111827;

  /* 功能色 */
  --success: #10B981;
  --warning: #F59E0B;
  --error: #EF4444;
}
```

### 间距系统
```css
/* 使用 Tailwind 的间距倍数 */
--spacing-1: 0.25rem;  /* 4px */
--spacing-2: 0.5rem;   /* 8px */
--spacing-4: 1rem;     /* 16px */
--spacing-6: 1.5rem;   /* 24px */
```

### 字体系统
```css
font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;

/* 标题 */
font-size: 1.5rem;  /* 24px */
font-weight: 600;

/* 正文 */
font-size: 1rem;    /* 16px */
font-weight: 400;
```

## 常见问题

### Q1: 流式输出卡顿怎么办？
**A**: 使用 Request Streaming API，逐块更新：

```typescript
const response = await fetch('/api/chat/stream');
const reader = response.body!.getReader();
const decoder = new TextDecoder();

while (true) {
  const { done, value } = await reader.read();
  if (done) break;

  const chunk = decoder.decode(value);
  updateMessage(chunk);
}
```

### Q2: 移动端适配怎么做？
**A**: 使用 Tailwind 响应式类：

```typescript
<div className="w-full md:w-3/4 lg:w-1/2 p-4 md:p-6">
  <ChatInterface />
</div>
```

### Q3: 如何处理长消息截断？
**A**: CSS + JS 结合：

```css
.message-content {
  max-height: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.message-content.expanded {
  max-height: none;
}
```

```typescript
const [expanded, setExpanded] = useState(false);
<button onClick={() => setExpanded(!expanded)}>
  {expanded ? '收起' : '展开'}
</button>
```

## 交付标准

### 代码清单
- [ ] 所有组件有 TypeScript 类型定义
- [ ] 所有组件有 PropTypes 或 TS 接口
- [ ] 所有 API 调用有错误处理
- [ ] 所有表单有验证
- [ ] 所有图片有懒加载

### 文档清单
- [ ] 组件使用说明
- [ ] API 对接文档
- [ ] 样式定制指南
- [ ] 部署说明

### 测试清单
- [ ] 组件单元测试
- [ ] 集成测试
- [ ] E2E 测试（关键流程）
- [ ] 性能测试（Lighthouse）
- [ ] 兼容性测试（浏览器）
